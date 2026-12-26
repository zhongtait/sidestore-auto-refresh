// Build real Darwin route messages without network access or private headers.
import Darwin
import Foundation

private typealias Loopback = LCRouterLoopback
private let lan: UInt32 = 0xc0a80100
private let tunnel: UInt32 = 0xc6120001
private let high = lan + 241
private let low = lan + 240
private let host = RTF_UP | RTF_HOST | RTF_STATIC | RTF_IFSCOPE

private func bytes<T>(_ value: T) -> [UInt8] { withUnsafeBytes(of: value, Array.init) }

private func address(_ ip: UInt32) -> [UInt8] {
    var value = sockaddr_in()
    value.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
    value.sin_family = sa_family_t(AF_INET)
    value.sin_addr.s_addr = ip.bigEndian
    return bytes(value)
}

private func route(_ ip: UInt32, index: UInt16 = 7, flags: Int32 = host,
                   gateway: [UInt8]? = nil, mask: [UInt8]? = nil) -> [UInt8] {
    var header = rt_msghdr()
    header.rtm_version = UInt8(RTM_VERSION)
    header.rtm_type = UInt8(RTM_GET)
    header.rtm_index = index
    header.rtm_flags = flags
    header.rtm_addrs = RTA_DST
    var payload = address(ip)
    if let gateway { header.rtm_addrs |= RTA_GATEWAY; payload += gateway }
    if let mask { header.rtm_addrs |= RTA_NETMASK; payload += mask }
    header.rtm_msglen = UInt16(MemoryLayout<rt_msghdr>.size + payload.count)
    return bytes(header) + payload
}

private func testRoutes() {
    var interfaces = Loopback.Interfaces(wifi: lan + 50, mask: 0xffffff00, wifiIndex: 4,
                                         tunnels: [7: tunnel], local: [lan + 50, tunnel])
    func select(_ routes: [UInt8]) -> UInt32? {
        routes.withUnsafeBytes { Loopback.select(interfaces, routes: $0) }
    }
    let pair = route(high) + route(low)
    let full: [UInt8] = [8, 0, 0, 0, 255, 255, 255, 255]
    let broad: [UInt8] = [7, 0, 0, 0, 255, 255, 255, 0]
    let empty: [UInt8] = [0, 0, 0, 0]
    let link: [UInt8] = [9, UInt8(AF_LINK), 7, 0, 0, 0, 0, 0, 0, 0, 0, 0]
    let noise = route(0, flags: RTF_UP | RTF_GATEWAY, gateway: address(tunnel + 1), mask: empty)
        + route(lan, flags: RTF_UP, mask: broad) + route(0x0a000001) + route(0x80000000)
        + route(lan + 35, index: 4) + route(lan + 38, flags: host | RTF_WASCLONED)
    precondition(select(pair) == high)
    precondition(select(noise + route(low) + route(high) + route(low)) == high)
    precondition(select(route(low, flags: RTF_UP, gateway: link, mask: full)
        + route(high, flags: RTF_UP, gateway: address(tunnel + 1), mask: full)) == high)
    precondition(select(route(low, mask: empty) + route(high)) == high)
    precondition(select(route(low) + route(high, flags: RTF_UP, mask: broad)) == nil)
    precondition(select(route(low) + route(high, flags: RTF_UP, mask: empty)) == nil)
    precondition(select(route(low) + route(0, flags: RTF_UP | RTF_GATEWAY, gateway: address(high))) == nil)
    let router = route(0, index: 4, flags: RTF_UP | RTF_GATEWAY, gateway: address(high), mask: empty)
    precondition(select(pair + router) == nil && select(router + pair) == nil)
    precondition(select(noise) == nil && select(route(low)) == nil)
    precondition(select(route(low) + route(high + 1)) == nil)
    precondition(select(pair + route(high + 1)) == nil)
    precondition(select(route(lan) + route(lan + 1)) == nil)
    precondition(select(route(lan + 254) + route(lan + 255)) == nil)
    precondition(select(route(lan + 49) + route(lan + 50)) == nil)
    for flag in [RTF_REJECT, RTF_BLACKHOLE, RTF_LLINFO, RTF_LOCAL, RTF_BROADCAST, RTF_WASCLONED] {
        precondition(select(route(low) + route(high, flags: host | flag)) == nil)
    }
    precondition(select(route(low) + route(high, flags: RTF_HOST)) == nil)
    interfaces.tunnels[8] = tunnel + 4
    precondition(select(route(low) + route(high, index: 8)) == nil)
    precondition(select(pair + route(high, index: 8)) == nil)
    interfaces.ipv6.insert(7)
    precondition(select(pair) == nil)
    interfaces.ipv6 = []
    interfaces.tunnels[7] = lan + 25
    precondition(select(pair) == nil)
    interfaces.tunnels[7] = tunnel
    interfaces.wifi = lan + 0x100 + 5
    precondition(select(pair) == nil)
    interfaces.wifi = lan + 0x200 + 5
    interfaces.mask = 0xfffff000
    precondition(select(pair) == high)
    interfaces.mask = 0xff00ff00
    precondition(select(pair) == nil)
    interfaces.mask = 0xffffff00
    interfaces.wifi = 0xcb007103
    precondition(select(route(0xcb007104) + route(0xcb007105)) == nil)
    interfaces.wifi = nil
    precondition(select(pair) == nil)
    interfaces.wifi = lan + 50
    for count in 0..<pair.count { precondition(select(Array(pair.prefix(count))) == nil) }
    // Never accept a partial snapshot, even if a pair was found before the bad record.
    var broken = route(low)
    broken[2] = 0
    precondition(select(pair + broken) == nil)
    broken = route(low, gateway: [255, 0, 0, 0])
    precondition(select(pair + broken) == nil)
    precondition(select(pair + [0]) == nil)
}

private func testPreferences() {
    let suite = "test.lc.loopback." + UUID().uuidString
    let defaults = UserDefaults(suiteName: suite)!
    defer { defaults.removePersistentDomain(forName: suite) }
    let key = "TunnelOverridePeerIp", peer = "192.168.1.241"
    func unused() -> String? { preconditionFailure("Disabled mode must not inspect routes") }
    precondition(Loopback.apply(peer: unused(), defaults: defaults) == .disabled)
    defaults.set(true, forKey: "useLocalVPN")
    precondition(Loopback.apply(peer: peer, defaults: defaults) == .registered)
    precondition(defaults.string(forKey: key) == peer)
    precondition(defaults.persistentDomain(forName: suite)?[key] == nil)
    precondition(Loopback.apply(peer: nil, defaults: defaults) == .notDetected)
    precondition(defaults.string(forKey: key) == "")
    defaults.set("192.168.1.112", forKey: key)
    precondition(Loopback.apply(peer: unused(), defaults: defaults) == .existing)
    precondition(defaults.string(forKey: key) == "192.168.1.112")
    defaults.set(true, forKey: "isCellularRefreshEnabled")
    precondition(Loopback.apply(peer: unused(), defaults: defaults) == .disabled)
    precondition(defaults.string(forKey: key) == "192.168.1.112")
    defaults.removeObject(forKey: key)
    precondition(defaults.string(forKey: key) == "")
    defaults.set(false, forKey: "isCellularRefreshEnabled")
    precondition(Loopback.apply(peer: peer, defaults: defaults) == .registered)
    defaults.set(false, forKey: "useLocalVPN")
    precondition(Loopback.apply(peer: unused(), defaults: defaults) == .disabled)
    precondition(defaults.string(forKey: key) == "")
    precondition(defaults.persistentDomain(forName: suite)?[key] == nil)
}

@main struct LoopbackTests {
    static func main() {
        testRoutes()
        testPreferences()
        print("ROUTER_LOOPBACK_PASS")
    }
}
