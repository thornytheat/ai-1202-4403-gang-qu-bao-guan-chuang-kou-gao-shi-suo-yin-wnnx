from .history import freshness, partition_observations, reconcile, select, selection_counts, signal_audit


class QueueEstimatesObservations:
    def __init__(self, settings):
        self.settings = settings

    def append(self, terminal_book_transaction, dispatch_form):
        latest = terminal_book_transaction.edition('observations')
        terminal_book_rows, dispatch_rejects = reconcile(latest.value or (), dispatch_form.get('rows'))
        actual = terminal_book_transaction.append('observations', dispatch_form.get('expected_generation'), dispatch_form.get('effective_at'), terminal_book_rows)
        if dispatch_rejects:
            terminal_book_transaction.record_rejected_observations(actual.generation, actual.starts, dispatch_rejects)
        return {'edition': actual.marker, 'stored': len(terminal_book_rows), 'rejected': dispatch_rejects}

    def at(self, terminal_book_transaction, counter_entries, as_of):
        terminal_book_version = terminal_book_transaction.edition('observations', at=as_of)
        terminal_book_history = partition_observations(terminal_book_version, counter_entries)
        present = {}
        for bulletin_target in counter_entries:
            counter_reference = bulletin_target.desk_code
            present[counter_reference] = select(terminal_book_history[counter_reference], as_of, bulletin_target.estimated_queue_min, self.settings)
        archived = terminal_book_transaction.rejected_observations(
            as_of, tuple(bulletin_target.desk_code for bulletin_target in counter_entries))
        if archived:
            present = self._attach_archived_rejects(present, archived)
        return terminal_book_version.marker, present

    @staticmethod
    def _attach_archived_rejects(present, archived):
        grouped = {}
        for issue in archived:
            payload = issue['payload'] or {}
            identifier = payload.get('identifier')
            if identifier not in present:
                continue
            record = {'reason': issue['reason'], 'generation': issue['generation'], 'happened': issue['happened'],
                      'row': issue['row'], 'observation': payload}
            grouped.setdefault(identifier, []).append(record)
        if not grouped:
            return present
        from dataclasses import replace

        return {identifier: replace(feature, rejected=tuple(list(feature.rejected) + grouped.get(identifier, ())))
                if identifier in grouped else feature
                for identifier, feature in present.items()}
