// LC_ROUTER_LOOPBACK_V1. Minimuxer races all utun gateways and destinations.
// A general-purpose packet tunnel can accept a TCP connect for many of them.
// Supply a temporary preference for a single pair of adjacent on-LAN host
// routes. The retained service still checks reachability and owns CoreDevice.
import Darwin
import Foundation

public enum LCRouterLoopback {
    struct Interfaces {
        var wifi: UInt32?
        var mask: UInt32?
        var wifiIndex: UInt16?
        var tunnels: [UInt16: UInt32] = [:]
        var ipv6 = Set<UInt16>()
        var local = Set<UInt32>()
    }

    static func interfaces() -> Interfaces? {
        var first: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&first) == 0 else { return nil }
        defer { freeifaddrs(first) }
        var result = Interfaces()
        var cursor = first
        while let item = cursor?.pointee {
            cursor = item.ifa_next
            guard item.ifa_flags & UInt32(IFF_UP) != 0, let address = item.ifa_addr else { continue }
            let name = String(cString: item.ifa_name)
            let tunnel = name.hasPrefix("utun") ? UInt16(exactly: if_nametoindex(item.ifa_name)) : nil
            if address.pointee.sa_family == AF_INET6, let tunnel {
                result.ipv6.insert(tunnel)
            }
            guard address.pointee.sa_family == AF_INET else { continue }
            func ipv4(_ pointer: UnsafePointer<sockaddr>) -> UInt32 {
                pointer.withMemoryRebound(to: sockaddr_in.self, capacity: 1) {
                    UInt32(bigEndian: $0.pointee.sin_addr.s_addr)
                }
            }
            let ip = ipv4(address)
            result.local.insert(ip)
            if name == "en0", let mask = item.ifa_netmask {
                guard result.wifi == nil else { return nil }
                result.wifi = ip
                result.mask = ipv4(mask)
                result.wifiIndex = UInt16(exactly: if_nametoindex(item.ifa_name))
            } else if let tunnel, tunnel != 0 {
                guard result.tunnels[tunnel] == nil else { return nil }
                result.tunnels[tunnel] = ip
            }
        }
        return result
    }

    private static func isPrivateLAN(_ ip: UInt32) -> Bool {
        ip >> 24 == 10 || ip >> 20 == 0xac1 || ip >> 16 == 0xc0a8
    }

    // Darwin NET_RT_DUMP uses the version 5 rt_msghdr (36-byte prefix,
    // 56-byte rt_metrics), followed by 4-byte-aligned variable sockaddrs.
    // As in the retained NetworkIfaceScanner, read the route ABI directly
    // because the public iOS SDK does not expose the complete net/route.h.
    static func select(_ interfaces: Interfaces, routes: UnsafeRawBufferPointer) -> UInt32? {
        guard let wifi = interfaces.wifi, isPrivateLAN(wifi), let mask = interfaces.mask, mask != 0,
              (~mask & (~mask &+ 1)) == 0 else { return nil }
        let network = wifi & mask
        let broadcast = network | ~mask
        guard wifi > network, wifi < broadcast else { return nil }
        let header = 92
        let up: UInt32 = 0x1, host: UInt32 = 0x4
        // Reject, link-layer cache, blackhole, cloned, local, broadcast,
        // multicast, condemned, router and dead routes.
        let excluded: UInt32 = 0x8 | 0x400 | 0x1000 | 0x20000 | 0xe00000 | 0x02000000 | 0x30000000
        var pairs: [UInt16: Set<UInt32>] = [:]
        var routers = Set<UInt32>()
        var offset = 0
        while offset < routes.count {
            guard routes.count - offset >= header else { return nil }
            func u16(_ pos: Int) -> UInt16 {
                routes.loadUnaligned(fromByteOffset: offset + pos, as: UInt16.self)
            }
            func u32(_ pos: Int) -> UInt32 {
                routes.loadUnaligned(fromByteOffset: offset + pos, as: UInt32.self)
            }
            let length = Int(u16(0))
            guard routes[offset + 2] == 5, length >= header, length <= routes.count - offset else { return nil }
            defer { offset += length }
            let index = u16(4), flags = u32(8), addresses = u32(12)
            guard flags & up != 0, flags & excluded == 0, addresses & 1 != 0 else { continue }
            let onWiFi = index == interfaces.wifiIndex
            // An ordinary LocalDevVPN tunnel already has an on-LAN address.
            let eligible = interfaces.tunnels[index].map { $0 & mask != network } == true
                && !interfaces.ipv6.contains(index)
            guard eligible || (onWiFi && flags & 2 != 0) else { continue }
            // Only destinations qualify. Gateways, /1 split routes and the
            // tunnel's own point-to-point address are never loopback hints.
            var pos = header
            var destination: UInt32?
            var gateway: UInt32?
            var hasFullMask = flags & host != 0
            for slot in 0...2 where addresses & (1 << slot) != 0 {
                guard pos + 2 <= length else { return nil }
                let n = Int(routes[offset + pos])
                let stride = n == 0 ? 4 : (n + 3) & ~3
                guard pos + stride <= length else { return nil }
                if slot < 2, n >= 8, routes[offset + pos + 1] == AF_INET {
                    let address = UInt32(bigEndian: u32(pos + 4))
                    if slot == 0 { destination = address } else { gateway = address }
                } else if slot == 2, n != 0 {
                    hasFullMask = n >= 8 && u32(pos + 4) == UInt32.max
                }
                pos += stride
            }
            if onWiFi, let gateway { routers.insert(gateway) }
            guard eligible, hasFullMask, let ip = destination, isPrivateLAN(ip), ip > network, ip < broadcast,
                  ip != wifi, !interfaces.local.contains(ip) else { continue }
            pairs[index, default: []].insert(ip)
        }
        // The router reflects both aliases identically. Use the higher one
        // consistently (the conventional Device IP), independent of dump order.
        guard pairs.count == 1, let peers = pairs.values.first, peers.count == 2,
              peers.isDisjoint(with: routers), let higher = peers.max(), peers.contains(higher - 1)
        else { return nil }
        return higher
    }

    public static var preferredPeer: String? {
        guard #available(iOS 26.4, *), let snapshot = interfaces(), snapshot.wifi != nil,
              !snapshot.tunnels.isEmpty else { return nil }
        var mib: [Int32] = [CTL_NET, PF_ROUTE, 0, AF_INET, NET_RT_DUMP, 0]
        var size = 0
        guard sysctl(&mib, 6, nil, &size, nil, 0) == 0, (1...4_194_304).contains(size) else { return nil }
        // The kernel may add route entries between these two sysctl calls.
        size = min(size + 8192, 4_194_304)
        var bytes = [UInt8](repeating: 0, count: size)
        guard sysctl(&mib, 6, &bytes, &size, nil, 0) == 0, size <= bytes.count,
              let peer = bytes.withUnsafeBytes({ select(snapshot, routes: UnsafeRawBufferPointer(rebasing: $0[..<size])) })
        else { return nil }
        return [24, 16, 8, 0].map { String((peer >> $0) & 255) }.joined(separator: ".")
    }

    public enum Hint: String {
        case registered, existing, notDetected, disabled
    }
    public static let observationKey = "LCRouterLoopbackObservationV1"

    // Registration has lower priority than an explicit SideStore preference.
    // The service reads the effective value for every configuration snapshot.
    // Clear our last hint on the next refresh if the routes or mode changed.
    static func apply(peer: @autoclosure () -> String?, defaults: UserDefaults) -> Hint {
        let key = "TunnelOverridePeerIp"
        let enabled = defaults.bool(forKey: "useLocalVPN") && !defaults.bool(forKey: "isCellularRefreshEnabled")
        let current = defaults.volatileDomain(forName: UserDefaults.registrationDomain)[key] as? String
        let explicit = defaults.string(forKey: key) != current
        let next = enabled && !explicit ? (peer() ?? "") : ""
        if (current ?? "") != next { defaults.register(defaults: [key: next]) }
        guard enabled else { return .disabled }
        guard !explicit, (defaults.string(forKey: key) ?? "") == next else { return .existing }
        return next.isEmpty ? .notDetected : .registered
    }
}
