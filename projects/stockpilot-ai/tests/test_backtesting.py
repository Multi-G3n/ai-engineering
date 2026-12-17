"""Phase 8: synthetic-only offline validation, forecasts, fairness and reports."""
import copy
import csv
import hashlib
import io
import json
import os
import subprocess
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from app.backtesting.baselines import METHODS, forecast
from app.backtesting.evaluation import evaluate
from app.backtesting.example import synthetic_export, run_example, verify_reports
from app.backtesting.metrics import accuracy
from app.backtesting.reporting import write_reports
from app.backtesting.validation import Dataset, load_dataset

START = date(2026, 1, 1)
ORIGIN = START+timedelta(days=60)


def targets(gaps=(), count=90, products=2, zero=False):
    rows = []
    for pid in range(1, products+1):
        for n in range(count):
            complete = n not in gaps
            rows.append(dict(product_id=pid, sku=f'TEST-{pid}', date=START+timedelta(days=n),
                             units_sold=(0 if zero else 10 if pid == 1 else n+1) if complete else None,
                             coverage_status='complete' if complete else 'unknown', is_complete_day=complete))
    return Dataset(tuple(rows), dict(schema_version='1.0', dataset_kind='retrospective', dataset_checksum='a'*64))


def backtest(dataset=None, **kwargs):
    return evaluate(dataset or targets(), kwargs.pop('start', ORIGIN),
                    kwargs.pop('end', ORIGIN+timedelta(days=9)), **kwargs)


@pytest.fixture
def exported(tmp_path):
    return synthetic_export(tmp_path/'dataset')


def rewrite_export(root, change=None, metadata_change=None):
    """Rehash deliberate corruption to test validation independently of digest checks."""
    files = {}
    for name in ('daily_demand.csv', 'demand_features.csv'):
        path = root/name
        reader = csv.DictReader(io.StringIO(path.read_text(encoding='utf-8')))
        fields, rows = reader.fieldnames, list(reader)
        if change:
            change(rows)
        buffer = io.StringIO(newline='')
        writer = csv.DictWriter(buffer, fieldnames=fields, lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)
        files[name] = buffer.getvalue().encode()
        path.write_bytes(files[name])
    metadata = json.loads((root/'dataset_metadata.json').read_text())
    metadata['file_checksums'] = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    metadata['dataset_checksum'] = hashlib.sha256(b''.join(files.values())).hexdigest()
    if metadata_change:
        metadata_change(metadata)
    (root/'dataset_metadata.json').write_text(json.dumps(metadata), encoding='utf-8')


def test_valid_phase7_input_preserves_nulls_zeros_and_classification(exported):
    dataset = load_dataset(exported)
    assert len(dataset.rows) == 572
    assert any(r['units_sold'] == 0 for r in dataset.rows)
    assert any(r['coverage_status'] == 'unknown' and r['units_sold'] is None for r in dataset.rows)
    assert any(r['coverage_status'] == 'incomplete' and r['units_sold'] is None for r in dataset.rows)
    assert dataset.metadata['dataset_kind'] == 'retrospective'
    assert 'generated_at' not in dataset.metadata


@pytest.mark.parametrize('field,value', [('schema_version','2.0'), ('dataset_kind','point_in_time'),
    ('dataset_checksum','bad'), ('row_counts',dict(daily=1, features=1)),
    ('effective_start','2025-01-01'), ('requested_end','2026-01-01'),
    ('as_of','2026-01-01'), ('product_selection','MISSING')])
def test_invalid_metadata(exported, field, value):
    rewrite_export(exported, metadata_change=lambda m: m.update({field:value}))
    with pytest.raises(ValueError):
        load_dataset(exported)


@pytest.mark.parametrize('filename', ['daily_demand.csv', 'demand_features.csv'])
def test_checksum_mismatch(exported, filename):
    with (exported/filename).open('ab') as stream:
        stream.write(b'corrupt')
    with pytest.raises(ValueError, match='checksum'):
        load_dataset(exported)


@pytest.mark.parametrize('kind', ['duplicate','gap','unordered','negative','nan','fractional','missing',
    'unverified','bad_date','bad_flag','status','source','sku','bad_money','zero_count','diagnostic'])
def test_invalid_canonical_rows(exported, kind):
    def change(rows):
        if kind == 'duplicate': rows.insert(1, dict(rows[0]))
        elif kind == 'gap': rows.pop(1)
        elif kind == 'unordered': rows[0], rows[1] = rows[1], rows[0]
        elif kind == 'negative': rows[0]['units_sold'] = '-1'
        elif kind == 'nan': rows[0]['units_sold'] = 'NaN'
        elif kind == 'fractional': rows[0]['units_sold'] = '1.5'
        elif kind == 'missing': rows[0]['units_sold'] = ''
        elif kind == 'unverified': rows[0]['is_complete_day'] = 'False'; rows[0]['coverage_status'] = 'unknown'
        elif kind == 'bad_date': rows[0]['date'] = '2026-02-30'
        elif kind == 'bad_flag': rows[0]['is_complete_day'] = 'yes'
        elif kind == 'status': rows[0]['coverage_status'] = 'invented'
        elif kind == 'source': rows[0]['data_source'] = 'unknown'
        elif kind == 'sku': rows[1]['sku'] = 'different'
        elif kind == 'bad_money': rows[0]['sales_value'] = 'Infinity'
        elif kind == 'zero_count': rows[0]['transaction_count'] = rows[0]['observed_transaction_count'] = '0'
        else: rows[0]['observed_units_sold'] = '999'
    rewrite_export(exported, change)
    # Ensure gap/duplicate cases reach structural validation rather than count checks.
    if kind in ('duplicate', 'gap'):
        delta = 1 if kind == 'duplicate' else -1
        rewrite_export(exported, metadata_change=lambda m: m.update(row_counts={k:v+delta for k,v in m['row_counts'].items()}))
    with pytest.raises(ValueError):
        load_dataset(exported)


def test_missing_columns_and_feature_row_mismatch(exported):
    # Required schema rejection remains distinct from checksum rejection.
    path = exported/'daily_demand.csv'
    path.write_bytes(path.read_bytes().replace(b'units_sold', b'bad_column', 1))
    metadata = json.loads((exported/'dataset_metadata.json').read_text())
    a, b = path.read_bytes(), (exported/'demand_features.csv').read_bytes()
    metadata['file_checksums']['daily_demand.csv'] = hashlib.sha256(a).hexdigest()
    metadata['dataset_checksum'] = hashlib.sha256(a+b).hexdigest()
    (exported/'dataset_metadata.json').write_text(json.dumps(metadata))
    with pytest.raises(ValueError, match='columns'):
        load_dataset(exported)


@pytest.mark.parametrize('method', METHODS)
def test_constant_and_confirmed_zero_forecasts(method):
    history = {START+timedelta(days=i): 0 for i in range(60)}
    assert forecast(history, ORIGIN, 30, method) == ([Decimal(0)]*30, None)
    assert forecast({}, ORIGIN, 1, method)[0] is None


def test_naive_and_seasonal_calendar_semantics():
    history = {ORIGIN-timedelta(days=i): i for i in range(1,8)}
    assert forecast(history, ORIGIN, 3, 'naive')[0] == [1,1,1]
    assert forecast(history, ORIGIN, 16, 'seasonal_naive')[0] == [7,6,5,4,3,2,1]*2+[7,6]
    history[ORIGIN-timedelta(days=1)] = None
    assert forecast(history, ORIGIN, 1, 'naive')[0] is None
    assert forecast(history, ORIGIN, 1, 'seasonal_naive')[0] == [7]
    assert forecast(history, ORIGIN, 7, 'seasonal_naive')[0] is None


@pytest.mark.parametrize('window', [7,14,28])
def test_strict_moving_average(window):
    history = {ORIGIN-timedelta(days=i): i for i in range(1,window+1)}
    expected = Decimal(window+1)/2
    assert forecast(history, ORIGIN, 30, f'moving_average_{window}')[0] == [expected]*30
    history[ORIGIN-timedelta(days=window)] = None
    assert forecast(history, ORIGIN, 1, f'moving_average_{window}')[0] is None


@pytest.mark.parametrize('complete_days', [0,6,7,28])
def test_stockpilot_parity_with_existing_application(tmp_path, complete_days):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from app.database import Base
    from app.models import (Product, SalesRecord, SalesTrackingDay, HistoricalSale,
                            HistoricalSalesCoverage, SalesImportBatch, User)
    from app.services import demand_forecast_history
    engine = create_engine(f"sqlite:///{tmp_path/'parity.db'}")
    Base.metadata.create_all(engine)
    history = {}
    try:
        with Session(engine) as db:
            db.add(Product(id=1, sku='PARITY', name='Synthetic', unit_price=Decimal('1'), stock_quantity=0))
            db.add(User(id=1, username='synthetic', password_hash='unused'))
            db.flush()
            db.add(SalesImportBatch(id=1, confirmation_key='parity', source='synthetic', filename='unused',
                file_sha256='0'*64, user_id=1, total_rows=0, imported_rows=0, duplicate_rows=0))
            db.flush()
            for offset in range(-1,30):
                day = ORIGIN-timedelta(days=offset)
                complete = 1 <= offset <= complete_days
                quantity = offset % 4 if complete else 9999
                history[day] = quantity if complete else None
                if offset % 2:
                    if quantity:
                        db.add(SalesRecord(product_id=1, sale_date=day, quantity_sold=quantity, unit_selling_price=Decimal('1')))
                    if complete:
                        db.add(SalesTrackingDay(product_id=1, sales_date=day))
                else:
                    if quantity:
                        db.add(HistoricalSale(product_id=1, sale_date=day, quantity_sold=quantity,
                            unit_selling_price=Decimal('1'), import_batch_id=1, external_sale_id=f'p/{offset}', source_line=2))
                    if complete:
                        db.add(HistoricalSalesCoverage(product_id=1, sales_date=day, source='synthetic', user_id=1, reason='synthetic'))
            db.commit()
            existing = demand_forecast_history(db, 1, ORIGIN).forecast
            new = forecast(history, ORIGIN, 1, 'stockpilot')[0]
            assert (None if new is None else new[0]) == (None if existing is None else existing.daily_average)
            if new is not None:
                assert new[0]*7 == existing.weekly_estimate
    finally:
        engine.dispose()


def test_stockpilot_window_28_inclusive_and_threshold():
    history = {ORIGIN-timedelta(days=i): i for i in (1,2,3,4,5,6,28)}
    history[ORIGIN-timedelta(days=29)] = 99999
    history[ORIGIN] = 99999
    assert forecast(history, ORIGIN, 1, 'stockpilot')[0] == [Decimal(49)/7]
    del history[ORIGIN-timedelta(days=28)]
    assert forecast(history, ORIGIN, 1, 'stockpilot')[0] is None


@pytest.mark.parametrize('value', [-1,float('nan'),float('inf'),True,'3'])
def test_invalid_forecast_values(value):
    with pytest.raises(ValueError):
        forecast({ORIGIN-timedelta(days=1):value}, ORIGIN, 1, 'naive')
    with pytest.raises(ValueError):
        accuracy([(1,value)])


def test_metric_formulas_fractional_and_bias():
    result = accuracy([(10,12),(20,17)])
    assert result['mae'] == Decimal('2.5')
    assert result['rmse'] == Decimal('6.5').sqrt()
    assert result['wape'] == Decimal(500)/30
    assert result['mean_bias'] == Decimal('-.5')
    assert result['percentage_bias'] == Decimal(-100)/30
    assert accuracy([(1,Decimal('1.25'))])['mean_bias'] == Decimal('.25')
    assert accuracy([(1,2)])['percentage_bias'] == 100


def test_empty_zero_and_perfect_metrics():
    assert all(v is None for k,v in accuracy([]).items() if k != 'sample_count')
    zero = accuracy([(0,0),(0,2)])
    assert zero['sample_count'] == 2 and zero['mae'] == 1
    assert zero['wape'] is None and zero['percentage_bias'] is None
    perfect = accuracy([(0,0),(10,10)])
    assert all(v == 0 for k,v in perfect.items() if k != 'sample_count')


def test_walk_forward_frozen_multi_day_forecasts_and_boundaries():
    result = backtest(horizons=(1,7,30), methods=('naive',), origin_step=3)
    origins = sorted({r['forecast_origin'] for r in result['daily']})
    assert origins == [ORIGIN+timedelta(days=i) for i in (0,3,6,9)]
    window = [r for r in result['daily'] if r['product_id']==2 and r['forecast_origin']==ORIGIN and r['horizon_days']==7]
    assert [r['predicted_demand'] for r in window] == [60]*7
    assert [r['actual_demand'] for r in window] == list(range(61,68))
    total = next(r for r in result['cumulative'] if r['product_id']==2 and r['forecast_origin']==ORIGIN and r['horizon_days']==7)
    assert total['total_predicted_demand'] == 420 and total['total_actual_demand'] == 448
    assert total['absolute_error'] == 28 and total['squared_error'] == 784
    overflow = [r for r in result['cumulative'] if r['horizon_days']==30]
    assert all(r['total_actual_demand'] is None and not r['evaluation_eligible'] for r in overflow)
    assert all('window_exceeds_evaluation_end' in r['unavailable_reason'] for r in overflow)


def test_target_future_coverage_and_cross_product_leakage():
    dataset = targets()
    before = backtest(dataset, horizons=(30,), origins=[ORIGIN])
    changed = copy.deepcopy(dataset)
    for row in changed.rows:
        if row['date'] >= ORIGIN or row['product_id']==2:
            row['units_sold'] = 987654
        if row['date'] >= ORIGIN and row['date'].day % 2:
            row.update(units_sold=None, coverage_status='unknown', is_complete_day=False)
    after = backtest(changed, horizons=(30,), origins=[ORIGIN])
    a = [(r['forecast_method'], r['target_date'], r['predicted_demand'], r['forecast_available']) for r in before['daily'] if r['product_id']==1]
    b = [(r['forecast_method'], r['target_date'], r['predicted_demand'], r['forecast_available']) for r in after['daily'] if r['product_id']==1]
    assert a == b


def test_incomplete_actual_windows_daily_vs_cumulative():
    result = backtest(targets(gaps=(62,), products=1), horizons=(7,), methods=('naive',), origins=[ORIGIN])
    assert sum(r['evaluation_eligible'] for r in result['daily']) == 6
    total = result['cumulative'][0]
    assert total['total_actual_demand'] is None and total['actual_complete_days']==6
    assert total['evaluation_coverage'] == Decimal(6)/7
    assert total['total_predicted_demand'] == 70


def test_fair_common_support_and_minimum_samples():
    result = backtest(targets(gaps=(59,), products=1), end=ORIGIN+timedelta(days=2),
                      horizons=(1,), methods=('stockpilot','naive'), min_comparison_samples=3)
    daily = [r for r in result['metrics'] if r['scope']=='daily']
    assert [r['sample_count'] for r in daily if r['support']=='method_specific'] == [3,2]
    assert [r['sample_count'] for r in daily if r['support']=='common_support'] == [2,2]
    assert result['comparison']['comparisons'][0]['lowest_mae_methods'] == []
    assert not result['comparison']['comparisons'][0]['sufficient_common_support']
    result = backtest(targets(gaps=(59,), products=1), end=ORIGIN+timedelta(days=2),
                      horizons=(1,), methods=('stockpilot','naive'), min_comparison_samples=2)
    assert result['comparison']['comparisons'][0]['sufficient_common_support']
    assert set(result['comparison']['comparisons'][0]['lowest_mae_methods']) == {'stockpilot','naive'}


def test_empty_common_support_and_empty_dataset():
    result = backtest(targets(count=5), horizons=(1,))
    assert all(not c['sufficient_common_support'] and c['common_sample_count_per_method']==0 for c in result['comparison']['comparisons'])
    result = backtest(Dataset((), targets().metadata))
    assert result['daily'] == [] and result['cumulative'] == []
    assert all(r['mae'] is None for r in result['metrics'])


@pytest.mark.parametrize('kwargs', [dict(start=ORIGIN+timedelta(days=10)), dict(horizons=()),
    dict(horizons=(0,)),dict(horizons=(1,1)),dict(horizons=(367,)),dict(methods=()),
    dict(methods=('bad',)),dict(methods=('naive','naive')),dict(origin_step=0),
    dict(min_comparison_samples=0), dict(origins=[]),dict(origins=[START]),dict(sku='MISSING')])
def test_invalid_evaluation_parameters(kwargs):
    with pytest.raises(ValueError):
        backtest(**kwargs)


def test_explicit_origins_product_selection_and_zero_evaluation():
    result = backtest(targets(zero=True), horizons=(1,), sku='TEST-2', origins=[ORIGIN+timedelta(days=2),ORIGIN])
    assert all(r['product_id']==2 for r in result['daily'])
    assert sorted({r['forecast_origin'] for r in result['daily']}) == [ORIGIN, ORIGIN+timedelta(days=2)]
    assert all(r['mae']==0 and r['wape'] is None for r in result['metrics'])


def test_deterministic_reports_checksums_and_safe_outputs(tmp_path):
    a = write_reports(backtest(origin_step=7), tmp_path/'a')
    b = write_reports(backtest(origin_step=7), tmp_path/'b')
    verify_reports(a)
    for file in a.iterdir():
        if file.name == 'backtest_metadata.json':
            ma, mb = [json.loads(p.read_text()) for p in (file,b/file.name)]
            assert ma.pop('generated_at') and mb.pop('generated_at')
            assert ma == mb
        else:
            assert file.read_bytes() == (b/file.name).read_bytes()
    original = (a/'forecast_predictions.csv').read_bytes()
    with pytest.raises(FileExistsError):
        write_reports(backtest(),a)
    assert (a/'forecast_predictions.csv').read_bytes() == original
    with pytest.raises(ValueError, match='traversal'):
        write_reports(backtest(),tmp_path/'..'/'escape')


def test_csv_formula_protection_and_empty_reports(tmp_path):
    result = backtest()
    result['daily'][0]['sku'] = '=1+1'
    path = write_reports(result,tmp_path/'formula')
    assert "'=1+1" in (path/'forecast_predictions.csv').read_text()
    empty = write_reports(backtest(Dataset((), targets().metadata)), tmp_path/'empty')
    assert len((empty/'forecast_predictions.csv').read_text().splitlines()) == 1


def test_cli_offline_without_application_database_import(exported,tmp_path):
    output = tmp_path/'cli'
    script = "import sys; from app.backtesting.__main__ import main; main(); assert 'app.database' not in sys.modules; assert 'app.config' not in sys.modules"
    command = [sys.executable,'-c',script,'--input-dir',str(exported),'--output-dir',str(output),
               '--start-date','2026-03-02','--end-date','2026-04-01','--horizons','1','7','--origin-step','7']
    environment = dict(os.environ, DATABASE_URL=f"sqlite:///{tmp_path/'must-not-exist.db'}", GEMINI_API_KEY='')
    result = subprocess.run(command, capture_output=True,text=True,env=environment)
    assert result.returncode==0, result.stderr
    assert not (tmp_path/'must-not-exist.db').exists()
    verify_reports(output)


@pytest.mark.parametrize('extra', [['--origin-step','0'],['--horizons','-1'],['--start-date','bad'],['--methods','bad']])
def test_cli_invalid_arguments(exported,tmp_path,extra,capsys):
    from app.backtesting.__main__ import main
    with pytest.raises(SystemExit) as error:
        main(['--input-dir',str(exported),'--output-dir',str(tmp_path/'unused'),
              '--start-date','2026-03-02','--end-date','2026-04-01',*extra])
    assert error.value.code==2
    assert not (tmp_path/'unused').exists()
    assert 'Traceback' not in capsys.readouterr().err


def test_synthetic_workflow(tmp_path):
    root, result = run_example(tmp_path/'synthetic')
    verify_reports(root/'reports')
    assert result['metadata']['total_products']==5
    assert result['metadata']['dataset_classification']=='retrospective'
    assert (root/'dataset'/'daily_demand.csv').exists()


def test_feature_and_daily_rows_must_agree(exported):
    path = exported/'demand_features.csv'
    contents = path.read_bytes().replace(b'SYNTHETIC-STABLE',b'OTHER-PRODUCT',1)
    path.write_bytes(contents)
    metadata = json.loads((exported/'dataset_metadata.json').read_text())
    metadata['file_checksums']['demand_features.csv'] = hashlib.sha256(contents).hexdigest()
    metadata['dataset_checksum'] = hashlib.sha256((exported/'daily_demand.csv').read_bytes()+contents).hexdigest()
    (exported/'dataset_metadata.json').write_text(json.dumps(metadata))
    with pytest.raises(ValueError,match='disagree'):
        load_dataset(exported)


def test_decimal_context_does_not_change_results():
    from decimal import localcontext
    expected = backtest(horizons=(7,),methods=('stockpilot',))
    with localcontext() as context:
        context.prec = 6
        assert backtest(horizons=(7,),methods=('stockpilot',)) == expected
        assert accuracy([(10,12),(20,17)])['wape'] == Decimal('16.66666666666666666666666667')


def test_empty_phase7_dataset_loading_and_safe_metadata(exported):
    rewrite_export(exported, change=lambda rows: rows.clear(),
                   metadata_change=lambda m: m.update(row_counts=dict(daily=0,features=0),
                                                      effective_start=None,effective_end=None,unrelated_secret='must-not-propagate'))
    dataset = load_dataset(exported)
    assert dataset.rows == ()
    assert 'unrelated_secret' not in dataset.metadata
    assert 'must-not-propagate' not in str(backtest(dataset))


def test_cli_existing_output_and_corrupt_input(exported,tmp_path,capsys):
    from app.backtesting.__main__ import main
    existing = tmp_path/'existing'
    existing.mkdir()
    args = ['--input-dir',str(exported),'--output-dir',str(existing),
            '--start-date','2026-03-02','--end-date','2026-03-03']
    with pytest.raises(SystemExit) as error:
        main(args)
    assert error.value.code==2 and 'already exists' in capsys.readouterr().err
    (exported/'daily_demand.csv').write_bytes(b'corrupt')
    with pytest.raises(SystemExit) as error:
        main(args)
    assert error.value.code==2 and 'checksum' in capsys.readouterr().err


def test_output_link_guard_without_windows_privilege(tmp_path,monkeypatch):
    from app.backtesting.reporting import reserve_directory
    target = tmp_path/'linked'
    original = Path.is_symlink
    monkeypatch.setattr(Path,'is_symlink',lambda path: path==target or original(path))
    with pytest.raises(ValueError,match='symlinks'):
        reserve_directory(target/'reports')
    assert not target.exists()


def test_short_history_and_no_recursive_actual_updates():
    data = targets(count=65, products=1)
    # A historical hole in a seasonal slot must remain unavailable for the whole
    # path, even though actual future observations would fill a recursive lookup.
    history = {r['date']:r['units_sold'] for r in data.rows}
    history[ORIGIN-timedelta(days=4)] = None
    assert forecast(history,ORIGIN,30,'seasonal_naive')[0] is None
    before = dict(history)
    forecast(history,ORIGIN,30,'naive')
    assert history == before


def test_generated_report_directories_are_ignored():
    project = Path(__file__).resolve().parents[1]
    result = subprocess.run(['git','check-ignore','backtests/synthetic/reports/forecast_predictions.csv'],
                            cwd=project,capture_output=True,text=True)
    assert result.returncode==0
