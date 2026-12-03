from collections import defaultdict
from dataclasses import asdict

from ..storage import Problem, many
from .contracts import CURRENT, LEGACY, QueueEstimatesFeature, QueueEstimatesObservation


def reconcile(existing, supplied):
    from ..storage import fingerprint

    applied = {QueueEstimatesObservation(**terminal_book_row).unique_key: terminal_book_row for terminal_book_row in existing}
    fingerprints = defaultdict(dict)
    payloads = {}
    problems = []
    for line_no, source in enumerate(many(supplied, 'rows'), 1):
        try:
            slip_datum = QueueEstimatesObservation.read(source)
        except Problem as error:
            problems.append({'row': line_no, 'reason': error.code, 'payload': _safe_payload(source)})
        else:
            item = asdict(slip_datum)
            checksum = fingerprint(item)
            counter_ref = slip_datum.unique_key
            fingerprints[counter_ref][line_no] = checksum
            payloads[(counter_ref, checksum)] = item
    for counter_ref, lines in fingerprints.items():
        hashes = set(lines.values())
        if counter_ref in applied:
            hashes.add(fingerprint(applied[counter_ref]))
        if len(hashes) == 1:
            applied[counter_ref] = payloads[(counter_ref, next(iter(hashes)))]
        else:
            problems.extend({'row': line_no, 'reason': 'conflicting_observation',
                             'payload': _safe_payload(payload_source(supplied, line_no))}
                            for line_no in lines)
    # Business identity ignores the delivery instant: the same desk/sampling moment/origin can only
    # ever carry one value. A late correction is rejected, never silently overwriting the original.
    business_problems, disputed_identities = _business_conflicts(applied, supplied)
    problems.extend(business_problems)
    if disputed_identities:
        applied = {key: snapshot for key, snapshot in applied.items()
                   if QueueEstimatesObservation(**snapshot).business_key not in disputed_identities}
    deduped = {(issue['row'], issue['reason'], encoded_key(issue.get('payload'))): issue for issue in problems}
    return [applied[identity] for identity in sorted(applied)], sorted(deduped.values(), key=lambda issue: issue['row'])


def encoded_key(payload):
    from ..storage import encoded

    return encoded(payload) if payload is not None else None


def _business_conflicts(applied, supplied):
    rows = many(supplied, 'rows')
    by_identity = defaultdict(list)
    for line_no, source in enumerate(rows, 1):
        try:
            datum = QueueEstimatesObservation.read(source)
        except Problem:
            continue
        by_identity[datum.business_key].append((line_no, datum))
    stored_values = defaultdict(set)
    for snapshot in applied.values():
        datum = QueueEstimatesObservation(**snapshot)
        stored_values[datum.business_key].add(datum.value)
    disputes = []
    disputed_identities = set()
    for identity, incoming in by_identity.items():
        values = {datum.value for _, datum in incoming} | stored_values.get(identity, set())
        if len(values) > 1:
            disputed_identities.add(identity)
            for line_no, _ in incoming:
                disputes.append({'row': line_no, 'reason': 'conflicting_observation',
                                 'payload': _safe_payload(rows[line_no - 1])})
    return disputes, disputed_identities


def payload_source(supplied, line_no):
    rows = supplied.get('rows') if isinstance(supplied, dict) else None
    if isinstance(rows, list) and 0 < line_no <= len(rows) and isinstance(rows[line_no - 1], dict):
        return rows[line_no - 1]
    return None


def _safe_payload(raw):
    if not isinstance(raw, dict):
        return None
    allowed = ('identifier', 'field', 'sampled', 'received', 'schema', 'unit', 'value', 'origin')
    return {name: raw[name] for name in allowed if name in raw}


def normalized(terminal_book_row, settings):
    if terminal_book_row.schema == 2 and terminal_book_row.unit == CURRENT:
        slip_value = terminal_book_row.value
    elif terminal_book_row.schema == 1 and terminal_book_row.unit == LEGACY:
        slip_value = terminal_book_row.value * settings['legacy_factor']
    else:
        return None
    if not 0 <= slip_value <= settings['signal_max']:
        return None
    return round(slip_value, 8)


def select(terminal_book_history, at, slip_baseline, settings):
    from bisect import bisect_right

    timeline = sorted(terminal_book_history, key=lambda obs: obs.received)
    until = bisect_right(timeline, at, key=lambda obs: obs.received)
    index = timeline[:until]
    if not index:
        return QueueEstimatesFeature(slip_baseline, 'baseline', None, 'no_observation_as_of')
    horizon = at - settings['feature_ttl']
    usable = [item for item in index if horizon < item.sampled <= at]
    if not usable:
        latest = max(item.sampled for item in index)
        return QueueEstimatesFeature(slip_baseline, 'baseline', None, 'expired_observation',
                                     rejected=({'reason': 'expired_observation', 'sampled': latest,
                                                'ttl_seconds': settings['feature_ttl'],
                                                'observations': _refs(index)},))
    converted = {item: normalized(item, settings) for item in usable}
    options = [(item, slip_value) for item, slip_value in converted.items() if slip_value is not None]
    if not options:
        return QueueEstimatesFeature(slip_baseline, 'baseline', None, 'incompatible_schema',
                                     rejected=tuple(_incompatible(item, settings) for item in usable
                                                    if converted[item] is None))
    return live_feature(options, at, settings)


def _refs(observations):
    return [item.describe() for item in sorted(observations, key=lambda item: (item.sampled, item.received, item.origin))]


def _incompatible(item, settings):
    record = item.describe()
    record['reason'] = 'incompatible_schema'
    record['detail'] = {'schema': item.schema, 'unit': item.unit,
                        'accepted_schema_unit': [(2, CURRENT), (1, LEGACY)]}
    return record


def live_feature(usable, at, settings):
    from statistics import median

    latest = max(terminal_book_row.sampled for terminal_book_row, _ in usable)
    minute = latest // 60
    in_minute = [(item, slip_value) for item, slip_value in usable if item.sampled // 60 == minute]
    votes = {}
    for terminal_book_row, slip_value in in_minute:
        terminal_book_previous = votes.get(terminal_book_row.origin)
        if terminal_book_previous is None or (terminal_book_row.sampled, terminal_book_row.schema, terminal_book_row.received) > (
                terminal_book_previous[0].sampled, terminal_book_previous[0].schema, terminal_book_previous[0].received):
            votes[terminal_book_row.origin] = (terminal_book_row, slip_value)

    trusted = {origin: ballot for origin, ballot in votes.items() if ballot[0].is_trusted(settings)}
    short_cut = settings.get('short_report_minutes', 0)
    unverified_names = set(settings.get('unverified_origins', ()))
    suppressed = []
    if trusted:
        chosen = dict(trusted)
        for origin, ballot in votes.items():
            item, slip_value = ballot
            if origin in trusted:
                continue
            record = item.describe()
            if origin in unverified_names and slip_value <= short_cut:
                # A single unverified short report cannot push aside a fresh multi-origin measurement.
                record['reason'] = 'unverified_short_report_suppressed'
                record['detail'] = {'trusted_origins': sorted(trusted), 'short_report_minutes': short_cut}
                suppressed.append(record)
            else:
                # Long or otherwise ordinary reports remain competing origin votes.
                chosen[origin] = ballot
    else:
        # No trusted multi-origin measurement this minute: unverified reports are the only available signal.
        chosen = votes
    amount = round(median(slip_value for _, slip_value in chosen.values()), 8)
    return QueueEstimatesFeature(amount, 'median', at - latest, None,
                   tuple(sorted((terminal_book_row.origin, terminal_book_row.sampled) for terminal_book_row, _ in chosen.values())),
                   tuple(sorted(suppressed, key=lambda record: (record['sampled'], record['origin']))))


def partition_observations(terminal_book_version, requested):
    """Bridge one edition to the current possible items and drop all unrelated histories."""
    counter_candidates = {counter.desk_code: [] for counter in requested}
    for snapshot in terminal_book_version.value or ():
        counter_ref = snapshot['desk_code']
        if counter_ref in counter_candidates:
            counter_candidates[counter_ref].append(QueueEstimatesObservation(**snapshot))
    return counter_candidates


def selection_counts(slip_signals):
    active = {key: slip_feature for key, slip_feature in slip_signals.items() if slip_feature.reason is None}
    unavailable = [key for key in sorted(slip_signals) if key not in active]
    report = {'headcount_estimate': unavailable}
    report['desk_queue_minutes'] = {counter_ref: item.value for counter_ref, item in sorted(active.items())}
    expected = sum(item.value for item in slip_signals.values())
    capacity = len(slip_signals)
    report['mean_counter_delay_min'] = round(expected / capacity, 3) if capacity else None
    report['estimates_over_quarter_hour'] = [counter_ref for counter_ref, snapshot in sorted(slip_signals.items()) if snapshot.value >= 15]
    valid_clock = [measure.age for measure in active.values() if measure.age is not None]
    report['oldest_timed_queue_s'] = max(valid_clock, default=None)
    return report


def freshness(slip_signals, horizon):
    updated = []
    near_expiry = []
    unsampled = []
    for reference, measurement in sorted(slip_signals.items()):
        if measurement.age is None:
            unsampled.append(reference)
            continue
        if measurement.age * 2 >= horizon:
            near_expiry.append(reference)
        else:
            updated.append(reference)
    return {'within_half_ttl': updated, 'older_readings': near_expiry, 'baseline_only': unsampled}


def signal_audit(slip_signals):
    """Per-desk evidence ledger embedded in the receipt at decision time."""
    ledger = {}
    for counter_ref in sorted(slip_signals):
        feature = slip_signals[counter_ref]
        ledger[counter_ref] = {
            'source': feature.source,
            'reason': feature.reason,
            'adopted': [{'origin': origin, 'sampled': sampled} for origin, sampled in feature.observations],
            'suppressed': list(feature.suppressed),
            'rejected': list(feature.rejected),
        }
    return ledger
