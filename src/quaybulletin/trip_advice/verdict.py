from .contracts import GO, MEASURED_SOURCES, NO_GO, STALE_REASONS, TripAdvice, TripWindow, UNCERTAIN


def _window_verdict(feature, slack, buffered_slack):
    """A fresh measurement can only promise GO; stale evidence never upgrades to GO."""
    measured = feature.source in MEASURED_SOURCES and feature.reason is None
    if measured:
        if buffered_slack >= 0:
            return GO
        if slack >= 0:
            return UNCERTAIN
        return NO_GO
    if slack < 0:
        return NO_GO
    return UNCERTAIN


def build_window(candidate, at, settings):
    entry = candidate.entry
    feature = candidate.feature
    wait_seconds = round(feature.value * 60)
    service_seconds = settings['service_seconds']
    buffer_seconds = settings.get('uncertainty_buffer_seconds', 0)
    projected = at + wait_seconds + service_seconds
    buffered = projected + buffer_seconds
    slack = entry.closes_at - projected
    buffered_slack = entry.closes_at - buffered
    verdict = _window_verdict(feature, slack, buffered_slack)
    basis = [
        f'query_time={at}',
        f'queue_minutes={feature.value}({feature.source})',
        f'wait_seconds={wait_seconds}',
        f'service_seconds={service_seconds}',
        f'projected_completion={projected}',
        f'closes_at={entry.closes_at}',
        f'slack_seconds={slack}',
        f'uncertainty_buffer_seconds={buffer_seconds}',
        f'buffered_slack_seconds={buffered_slack}',
        f'signal_reason={feature.reason}',
    ]
    return TripWindow(entry.desk_code, entry.terminal, entry.closes_at, feature.value,
                      feature.source, feature.reason, projected, slack, buffered,
                      buffered_slack, verdict, basis)


def advise(counter_candidates, at, settings):
    windows = tuple(build_window(candidate, at, settings) for candidate in counter_candidates)
    risks = tuple(_risks(window) for window in windows if window.verdict == UNCERTAIN)
    if any(window.verdict == GO for window in windows):
        verdict = GO
        summary = 'at_least_one_window_can_finish_with_buffer'
    elif any(window.verdict == UNCERTAIN for window in windows):
        verdict = UNCERTAIN
        summary = 'no_fresh_measurement_confirms_the_trip'
    elif windows:
        verdict = NO_GO
        summary = 'every_window_closes_before_completion'
    else:
        verdict = NO_GO
        summary = 'no_window_available'
    return TripAdvice(verdict, at, settings['service_seconds'],
                      settings.get('uncertainty_buffer_seconds', 0), windows, summary, risks)


def _risks(window):
    if window.signal_reason in STALE_REASONS:
        return (f'{window.identifier}: {window.signal_reason}; register fallback queue estimate '
                f'{window.queue_minutes} min cannot confirm completion, the last usable window may be missed')
    return (f'{window.identifier}: projected completion fits only without the safety buffer '
            f'(slack {window.slack_seconds}s, buffered slack {window.buffered_slack_seconds}s)')
