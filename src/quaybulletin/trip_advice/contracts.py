from dataclasses import dataclass, field


# Verdict vocabulary kept stable for clients and receipts.
GO = 'go'
NO_GO = 'no_go'
UNCERTAIN = 'uncertain'

# Feature sources that represent a measured queue rather than a register estimate.
MEASURED_SOURCES = {'median'}
# Feature reasons that mean no fresh measurement backs the value.
STALE_REASONS = {'expired_observation', 'no_observation_as_of', 'incompatible_schema'}


@dataclass(frozen=True)
class TripWindow:
    identifier: str
    district: str
    closes_at: int
    queue_minutes: float
    signal_source: str
    signal_reason: str | None
    projected_completion: int
    slack_seconds: int
    buffered_completion: int
    buffered_slack_seconds: int
    verdict: str
    basis: list = field(default_factory=list)

    def describe(self):
        return {
            'identifier': self.identifier,
            'district': self.district,
            'closes_at': self.closes_at,
            'queue_minutes': self.queue_minutes,
            'signal_source': self.signal_source,
            'signal_reason': self.signal_reason,
            'projected_completion': self.projected_completion,
            'slack_seconds': self.slack_seconds,
            'buffered_completion': self.buffered_completion,
            'buffered_slack_seconds': self.buffered_slack_seconds,
            'verdict': self.verdict,
            'basis': list(self.basis),
        }


@dataclass(frozen=True)
class TripAdvice:
    verdict: str
    decided_at: int
    service_seconds: int
    uncertainty_buffer_seconds: int
    windows: tuple[TripWindow, ...]
    summary: str
    risks: tuple[str, ...]

    def describe(self):
        return {
            'verdict': self.verdict,
            'decided_at': self.decided_at,
            'service_seconds': self.service_seconds,
            'uncertainty_buffer_seconds': self.uncertainty_buffer_seconds,
            'summary': self.summary,
            'risks': list(self.risks),
            'windows': [window.describe() for window in self.windows],
        }
