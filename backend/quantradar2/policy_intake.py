"""Offline preflight for original-report data; presence is not qualification."""
import hashlib
from pathlib import Path

import pandas as pd

DATASETS = {
    'national_holdings': dict(period='2010-01-01..2024-05-31', fields=[
        'observation_date', 'available_at', 'security', 'entity', 'shares',
        'restricted_status', 'source', 'revision_id']),
    'stock_pit': dict(period='2010-01-01..2024-05-31', fields=[
        'observation_date', 'available_at', 'security', 'close_unadjusted',
        'free_float_shares', 'index_memberships', 'is_st', 'paused',
        'high_limit', 'low_limit', 'source', 'revision_id']),
    'index_wind': dict(period='per-report inception..2021-07-21; BOC to 2024-05-31', fields=[
        'observation_date', 'available_at', 'security', 'close',
        'source', 'revision_id']),
    'funding_pit': dict(period='full per-indicator history..2021-05-31', fields=[
        'observation_date', 'available_at', 'security', 'indicator', 'value',
        'unit', 'frequency', 'source', 'revision_id']),
    'etf_history': dict(period='2013-01-01..2024-07-31; include liquidated funds', fields=[
        'observation_date', 'available_at', 'security', 'shares', 'unit_nav',
        'share_unit', 'split_factor', 'listing_date', 'liquidation_date',
        'source', 'revision_id']),
    'ubs_universe': dict(period='2024-02-23 original 19/19/7/9 ETF list', fields=[
        'security', 'index_group', 'source']),
    'etf_turnover': dict(period='2023-01-01..2024-02-23', fields=[
        'observation_date', 'available_at', 'security', 'amount_cny',
        'source', 'revision_id']),
    'sector_mapping': dict(period='2023 annual-report snapshot + author manual overrides', fields=[
        'security', 'industry_sw2021', 'weight', 'manual_override',
        'tracking_index', 'source']),
    'sector_indexes': dict(period='2015-12-31..2024-07-31', fields=[
        'observation_date', 'available_at', 'security', 'close',
        'source', 'revision_id']),
}


def inspect_inputs(directory):
    """Validate only declared CSVs. Never inspect credentials or guess vendors.

    Timezone, schema and file hashes are preliminary checks. Full coverage,
    licensing, source parity and undisclosed author conventions remain gates.
    """
    directory = Path(directory)
    items = []
    for name, spec in DATASETS.items():
        path = directory / (name + '.csv')
        row = dict(dataset=name, required_period=spec['period'],
                   required_fields=spec['fields'], path=str(path),
                   status='missing', qualified=False)
        if path.is_file():
            before = hashlib.sha256(path.read_bytes()).hexdigest()
            try:
                frame = pd.read_csv(path, dtype=str, keep_default_na=False)
                missing = sorted(set(spec['fields']) - set(frame))
                if missing or frame.empty:
                    raise ValueError('Missing columns or rows: ' + ', '.join(missing))
                for field in ('available_at',):
                    if field in frame:
                        for value in frame[field]:
                            stamp = pd.Timestamp(value)
                            if pd.isna(stamp) or stamp.tzinfo is None:
                                raise ValueError('Publication timestamp requires timezone')
                if hashlib.sha256(path.read_bytes()).hexdigest() != before:
                    raise ValueError('Dataset changed during intake')
                row.update(status='schema_checked_unqualified', rows=len(frame), sha256=before)
            except (ValueError, OSError) as error:
                row.update(status='invalid', error=str(error))
        items.append(row)
    return dict(status='blocked', strict_reproduction_ready=False,
                optimization_allowed=False, datasets=items,
                reason='Schema presence alone cannot establish original-source parity, '
                       'point-in-time coverage or five-report numerical acceptance.')
