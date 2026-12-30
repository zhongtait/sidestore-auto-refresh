"""Observe a loopback route pair without treating routes as device readiness."""

_BEGIN = '                       "network_preflight": "pending",'
_RUN = '        guard let runID = beginRun(source: source, manual: manual, requestID: manualRequestID,'
_CHECK = 'allowForegroundActivation: manual && source != "vpn_return" && task == nil'
_RETRY = '                LiveContainerHeartbeatReadinessRetryPolicy.permitsRetry('
_RECOVER = '            LiveContainerVPNRefreshRecoveryPolicy.permitsRecovery(error: error,'
_ATTEMPT = '        try await LiveContainerRefreshBridge.refreshAllApps(runID: runID)'
_FAILED = '        runRecord["terminal_intent"] = "failed"'

APP_EDITS = (
    (_RUN, '        let loopbackPeer = LCRouterLoopback.preferredPeer\n' +
     _RUN.replace("manual: manual,", "manual: manual, hasLoopbackPair: loopbackPeer != nil,"), 1),
    ('func beginRun(source: String, manual: Bool, requestID:',
     'func beginRun(source: String, manual: Bool, hasLoopbackPair: Bool = false, requestID:', 1),
    (_BEGIN, _BEGIN + '''
                       // LC_ROUTER_LOOPBACK_V1: observed routes, not the endpoint used by SideStore.
                       "router_loopback_pair": hasLoopbackPair ? "detected" : "notDetected",''', 1),
    (_CHECK + ',', _CHECK + ' && loopbackPeer == nil,', 1),
    ('hasBackgroundTask: task != nil, activationAlreadyAttempted:',
     'hasBackgroundTask: task != nil, loopbackPeer: loopbackPeer, activationAlreadyAttempted:', 1),
    ('                                                       hasBackgroundTask: Bool,',
     '                                                       hasBackgroundTask: Bool, loopbackPeer: String?,', 1),
    (_RECOVER, '''            guard loopbackPeer == nil, LCRouterLoopback.preferredPeer == nil else { return false }
            return LiveContainerVPNRefreshRecoveryPolicy.permitsRecovery(error: error,''', 1),
    # mayRetry runs both before waiting and after the fresh Wi-Fi/utun check.
    (_RETRY, '''                if let loopbackPeer, LCRouterLoopback.preferredPeer != loopbackPeer { return false }
                return LiveContainerHeartbeatReadinessRetryPolicy.permitsRetry(''', 1),
    # A second, already permitted attempt has the same run ID. Never attribute
    # the first attempt's service observation to a later dispatch.
    (_ATTEMPT, '        defaults.removeObject(forKey: LCRouterLoopback.observationKey)\n' + _ATTEMPT, 1),
    (_FAILED, '''        if let observation = defaults.dictionary(forKey: LCRouterLoopback.observationKey),
           observation["run_id"] as? String == runID,
           let raw = observation["hint"] as? String, let hint = LCRouterLoopback.Hint(rawValue: raw) {
            runRecord["router_loopback_hint"] = hint.rawValue
        }
''' + _FAILED, 1),
)

_FAILURE = '        if failure?.operation != "refresh" {'
_NETWORK = r'''"network_preflight=\(recordScalar("network_preflight"))",'''

SHELL_EDITS = (
    (_FAILURE, '''        // LC_ROUTER_LOOPBACK_V1: never include addresses or untrusted ledger data.
        let loopbackPair: String
        switch record["router_loopback_pair"] as? String {
        case "detected": loopbackPair = "detected"
        case "notDetected": loopbackPair = "notDetected"
        default: loopbackPair = "unknown"
        }
        let loopbackHint = LCRouterLoopback.Hint(rawValue: record["router_loopback_hint"] as? String ?? "")?.rawValue ?? "unknown"
''' + _FAILURE, 1),
    (_NETWORK, _NETWORK + r'''
            "router_loopback_pair=\(loopbackPair)", "router_loopback_hint=\(loopbackHint)",''', 2),
)
