"""Shared limits used by the native relay, Codex readers, and the published UI."""
import json
import os
from pathlib import Path
import time

ROOT = Path(__file__).resolve().parents[1]
LIMITS_FILE = Path('library/figma-profile/read-limits.json')
_LIMITS_CACHE = {}


def read_limits(root=ROOT):
    root = Path(root)
    path = root / LIMITS_FILE
    safe_cutoff = time.time_ns() - 2_000_000_000
    cache_key = os.fspath(root)
    try:
        st = os.stat(path)
    except OSError:
        st = None
    sig = None
    cacheable = False
    if st is not None:
        sig = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
        cacheable = st.st_mtime_ns < safe_cutoff and st.st_ctime_ns < safe_cutoff
        cached = _LIMITS_CACHE.get(cache_key)
        if cacheable and cached is not None and cached[0] == sig:
            return dict(cached[1])
    data = json.loads(path.read_bytes())
    if type(data.get('maxNodes')) is not int or data['maxNodes'] <= 0:
        raise ValueError('Read limits require a positive integer maxNodes')
    if cacheable:
        _LIMITS_CACHE[cache_key] = (sig, dict(data))
    return data


def control_transport(policy):
    limits = policy['controlTransport']
    def positive(value):
        return type(value) is int and 0 < value <= 2**53-1
    for field in ('replyBytes','historyDetailReplyBytes','readinessReplyBytes','relayReplyBytes','changeReplyBytes'):
        if not positive(limits.get(field)):
            raise ValueError(f'Invalid control transport field: {field}')
    for field in ('normal','largeRead'):
        frame = limits[field]
        if (not positive(frame.get('bodyBytes')) or not positive(frame.get('readbackBytes'))
                or frame['bodyBytes'] < frame['readbackBytes']):
            raise ValueError(f'Invalid control transport envelope: {field}')
    if any(limits['normal'][key] >= limits['largeRead'][key] for key in ('bodyBytes','readbackBytes')):
        raise ValueError('Large signed reads require a larger envelope than ordinary traffic')
    return limits


ENDPOINT_TIMEOUTS = frozenset({'probe', 'request', 'bulkRequest', 'longPollSlack', 'pollHold', 'metricsIngest',
                               'serverRead', 'serverLongPoll', 'serverMetricsIngest', 'localServerRead',
                               'pluginRequest'})
ENDPOINT_PORTS = frozenset({'control', 'draftReview', 'ownedWorkspace'})


def control_endpoint(policy):
    """Validate the loopback endpoint SSoT shared by Python tools and the plugin runtime."""
    import runtime_limits

    endpoint = policy['controlEndpoint']
    if set(endpoint) != {'bindHost', 'originHost', 'loopbackHosts', 'defaultPorts', 'timeoutsMs'}:
        raise ValueError('Control endpoint requires exactly bindHost, originHost, loopbackHosts, defaultPorts and timeoutsMs')
    hosts = endpoint['loopbackHosts']
    if (not isinstance(hosts, list) or len(set(hosts)) != len(hosts)
            or not all(isinstance(host, str) and host for host in hosts)
            or endpoint['bindHost'] not in hosts or endpoint['originHost'] not in hosts):
        raise ValueError('Control endpoint hosts must be unique loopback names that include bind and origin hosts')
    ports = endpoint['defaultPorts']
    if set(ports) != ENDPOINT_PORTS or not all(type(port) is int and port in runtime_limits.UNPRIVILEGED_PORTS
                                               for port in ports.values()):
        raise ValueError('Control endpoint default ports must be unprivileged TCP ports')
    timeouts = endpoint['timeoutsMs']
    if set(timeouts) != ENDPOINT_TIMEOUTS or not all(
            type(value) is int and 0 < value <= runtime_limits.NETWORK['maxControlPolicyTimeoutMs']
            for value in timeouts.values()):
        raise ValueError('Control endpoint timeouts must be positive millisecond integers')
    if timeouts['pollHold'] >= min(timeouts['request'], timeouts['pluginRequest']):
        raise ValueError('A held plugin poll must end before its client request timeout')
    return endpoint

MAX_NODES = read_limits()['maxNodes']
