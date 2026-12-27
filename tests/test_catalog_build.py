"""Real local Git/LFS integration; no external corpus or hardware required."""
import gzip
import hashlib
import json
import shutil
import sqlite3
import subprocess

import pytest

from oeis_learn import catalog_build as corpus
from oeis_learn.catalog_files import read


def config():
    return dict(version='oeis-corpus/v1', cache='corpus', stripped='stripped.gz', revision=None,
                max_source_bytes=1 << 30, max_projection_bytes=1 << 20,
                free_disk_floor_bytes=1, seconds=120, attempts=2,
                retry_seconds=1, concurrent_transfers=2)


@pytest.fixture
def upstream(tmp_path, monkeypatch):
    if not shutil.which('git-lfs'):
        pytest.skip('Git LFS required; installed in both project images')
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', '/dev/null')
    monkeypatch.setenv('GIT_LFS_SKIP_SMUDGE', '1')
    source, remote = tmp_path / 'source', tmp_path / 'remote.git'
    subprocess.run(['git', 'init', '-q', str(source)], check=True)
    subprocess.run(['git', 'init', '-q', '--bare', str(remote)], check=True)
    corpus.git(source, 'lfs', 'install', '--local', '--skip-repo')
    (source / '.gitattributes').write_text('files/** filter=lfs diff=lfs merge=lfs -text\n')
    (source / 'time.txt').write_text('fixture snapshot\n')
    payloads = {}
    for n, keyword, count in [(1, 'nonn', 120), (2, 'nonn', 40), (3, 'fini', 120),
                               (4, 'tabl', 120), (5, 'nonn', 0), (6, 'nonn', 120)]:
        aid = f'A{n:06d}'
        seq = source / f'seq/{aid[:4]}/{aid}.seq'
        seq.parent.mkdir(parents=True, exist_ok=True)
        seq.write_text(f'%N {aid} SECRET formula must not become a target\n'
                       f'%S {aid} 0,{n},{2*n}\n%O {aid} -2,1\n%K {aid} {keyword}\n')
        if count:
            raw = ''.join(f'{i - 2} {i*n}\n' for i in range(count)).encode()
            path = source / f'files/{aid[:4]}/b{n:06d}.txt'
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            payloads[n] = raw
    (source / 'files/A000/attachment.pdf').write_bytes(b'unrequested supporting attachment')
    corpus.git(source, 'add', '.')
    corpus.git(source, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
             'commit', '-qm', 'full corpus fixture')
    corpus.git(source, 'remote', 'add', 'origin', str(remote))
    corpus.git(source, 'push', '-q', 'origin', 'HEAD')
    corpus.git(source, 'lfs', 'push', '--all', 'origin')
    monkeypatch.setattr(corpus, 'REPOSITORY', str(remote))
    with gzip.open(tmp_path / 'stripped.gz', 'wt') as stream:
        stream.write('# retained cache\nA000001 ,0,1,2,\nA000002 ,9,8,7,\n')
    return remote, payloads


def results(tmp_path):
    with sqlite3.connect(tmp_path / 'corpus/inventory.sqlite') as db:
        return {aid: json.loads(result) for aid, result in db.execute('SELECT aid,result FROM processed')}


def test_stopped_sample_keeps_git_and_lfs_originals_offline(tmp_path, upstream):
    from contextlib import closing
    from fixtures.format6_cut import _catalog
    from oeis_learn import _native, archive_reader

    # Recovering a single offset needs both the original Git entry and its LFS b-file.
    source = tmp_path / 'source'
    seq = source / 'seq/A000/A000001.seq'
    seq.write_text(seq.read_text().replace('-2,1', '-2'))
    corpus.git(source, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
               'commit', '-qam', 'single offset')
    corpus.git(source, 'push', '-q', 'origin', 'HEAD')
    assert corpus.prepare(tmp_path, config())['status'] == 'COMPLETE'
    original, sample = tmp_path / 'corpus', tmp_path / 'sample'
    rows = results(tmp_path)
    raw = rows['A000001']['raw_path']
    assert raw.startswith('oeisdata.git/lfs/objects/')
    expected = _native.CatalogReader(str(original)).prompt('A000001')
    with closing(archive_reader.immutable_image(original / 'inventory.sqlite')) as db:
        _, blobs = _catalog(original, db, sample, {'A000001'})
    original.rename(tmp_path / 'offline')
    assert blobs == 1 and (sample / raw).read_bytes() == upstream[1][1]
    assert not (sample / rows['A000002']['raw_path']).exists()
    assert json.loads(expected)['terms'] and _native.CatalogReader(str(sample)).prompt('A000001') == expected


def test_full_inventory_native_single_fetch_resume_and_classification(tmp_path, upstream, monkeypatch):
    original, calls = corpus.launch, []
    def counted(argv, *args, **kwargs):
        calls.append(argv)
        return original(argv, *args, **kwargs)
    monkeypatch.setattr(corpus, 'launch', counted)
    report = corpus.prepare(tmp_path, config())
    assert report['status'] == 'COMPLETE'
    assert report['counts']['PROCESSED'] == 6
    assert report['counts']['eligible100'] == 2
    rows = results(tmp_path)
    assert rows['A000001']['cache'] == 'VERIFIED_MAIN_TERMS'
    assert rows['A000002']['cache'] == 'DIFFERENT_RELEASE_OR_TERMS'
    assert rows['A000003']['values'] and 'finite' in rows['A000003']['reasons']
    assert rows['A000004']['values'] and 'table' in rows['A000004']['reasons']
    assert rows['A000005']['available_terms'] == 3
    manifest = read(tmp_path / 'corpus/indexed/manifest.json')
    assert len(manifest['records']) == 2
    assert 'SECRET' not in json.dumps(rows)
    lfs_fetches = [cmd for cmd in calls if 'lfs' in cmd and 'fetch' in cmd]
    assert len(lfs_fetches) == 1 and '--all' not in lfs_fetches[0]
    assert '--include=files/**/b*.txt' in lfs_fetches[0]
    attachment_oid = hashlib.sha256(b'unrequested supporting attachment').hexdigest()
    assert not list((tmp_path / 'corpus/oeisdata.git/lfs/objects').rglob(attachment_oid))
    monkeypatch.setattr(corpus, 'inspect_bfile', lambda *a: pytest.fail('reparsed completed b-file'))
    assert corpus.prepare(tmp_path, config())['status'] == 'COMPLETE'
    assert len([cmd for cmd in calls if 'lfs' in cmd and 'fetch' in cmd]) == 1

def test_transient_native_failure_retries_queue_without_python_batches(tmp_path, upstream, monkeypatch):
    real, attempts = corpus.launch, []
    def flaky(argv, *args, **kwargs):
        if 'lfs' in argv and 'fetch' in argv:
            attempts.append(argv)
            if len(attempts) == 1:
                raise RuntimeError('transient native transfer failure')
        return real(argv, *args, **kwargs)
    monkeypatch.setattr(corpus, 'launch', flaky)
    monkeypatch.setattr(corpus.time, 'sleep', lambda _: None)
    assert corpus.prepare(tmp_path, config())['status'] == 'COMPLETE'
    assert len(attempts) == 2 and attempts[0] == attempts[1]


def test_missing_object_continues_independent_entries_and_later_resumes(tmp_path, upstream, monkeypatch):
    remote, payloads = upstream
    oid = hashlib.sha256(payloads[6]).hexdigest()
    original = remote / 'lfs/objects' / oid[:2] / oid[2:4] / oid
    original.unlink()
    monkeypatch.setattr(corpus.time, 'sleep', lambda _: None)
    report = corpus.prepare(tmp_path, config())
    assert report['status'] == 'PARTIAL'
    assert report['counts']['BLOCKED'] == 1
    assert report['counts']['PROCESSED'] == 5
    assert not (tmp_path / 'corpus/indexed/manifest.json').exists()
    original.write_bytes(payloads[6])
    real, inspected = corpus.inspect_bfile, []
    def inspected_once(path, *args):
        inspected.append(path.name)
        return real(path, *args)
    monkeypatch.setattr(corpus, 'inspect_bfile', inspected_once)
    assert corpus.prepare(tmp_path, config())['status'] == 'COMPLETE'
    assert inspected == [oid]
    retained = list((tmp_path / 'corpus/diagnostics').glob('attempt-*/prior-object-failures.jsonl'))
    assert any(oid in p.read_text() for p in retained)


def test_declared_budget_blocks_fetch_without_dropping_inventory(tmp_path, upstream, monkeypatch):
    real = corpus.launch
    def guard(argv, *args, **kwargs):
        assert not ('lfs' in argv and 'fetch' in argv)
        return real(argv, *args, **kwargs)
    monkeypatch.setattr(corpus, 'launch', guard)
    report = corpus.prepare(tmp_path, dict(config(), max_source_bytes=1))
    assert report['status'] == 'PARTIAL' and report['counts']['BLOCKED'] == 5
    assert report['counts']['PROCESSED'] == 1
    assert 'increase reserved source allowance' in report['fetch_error']


def test_changed_raw_and_projection_fail_closed(tmp_path, upstream):
    corpus.prepare(tmp_path, config())
    row = results(tmp_path)['A000001']
    raw = tmp_path / 'corpus' / row['raw_path']
    raw.write_bytes(b'0 99\n')
    assert corpus.prepare(tmp_path, config())['status'] == 'PARTIAL'
    assert results(tmp_path)['A000001']['status'] == 'BLOCKED'
    # A previously published immutable manifest is historical, never a PASS for
    # the latest failed invocation; selected source files are independently hashed.
    projection = tmp_path / 'corpus' / results(tmp_path)['A000006']['projections']['terms']['path']
    projection.write_text('tampered')
    with pytest.raises(ValueError, match='projection changed'):
        corpus.prepare(tmp_path, config())




def test_interruption_commits_finished_entries_before_resume(tmp_path, upstream, monkeypatch):
    real, seen = corpus.inspect_bfile, []
    def interrupt(path, *args):
        seen.append(path)
        if len(seen) == 2:
            raise KeyboardInterrupt()
        return real(path, *args)
    monkeypatch.setattr(corpus, 'inspect_bfile', interrupt)
    with pytest.raises(KeyboardInterrupt):
        corpus.prepare(tmp_path, config())
    report = read(tmp_path / 'corpus/diagnostics/result.json')
    assert report['status'] == 'PARTIAL' and report['counts']['PROCESSED'] == 1
    done = seen[0]
    def resume(path, *args):
        assert path != done
        return real(path, *args)
    monkeypatch.setattr(corpus, 'inspect_bfile', resume)
    assert corpus.prepare(tmp_path, config())['status'] == 'COMPLETE'


def test_cache_change_and_projection_allowance_fail_closed(tmp_path, upstream):
    result = corpus.prepare(tmp_path, dict(config(), max_projection_bytes=1))
    assert result['status'] == 'PARTIAL' and result['counts']['eligible100'] == 0
    assert corpus.prepare(tmp_path, config())['status'] == 'COMPLETE'
    with gzip.open(tmp_path / 'stripped.gz', 'wt') as stream:
        stream.write('A000001 ,1,2,3,\n')
    with pytest.raises(ValueError, match='stripped cache changed'):
        corpus.prepare(tmp_path, config())






def test_internal_format_line_boundaries_and_signed_values():
    assert corpus.main_terms('%S A000001 1,2\n%T A000001 3,4,\n%U A000001 5\n', 'A000001') == ['1','2','3','4','5']
    assert corpus.main_terms('%S A000001 1,2\n%V A000001 -1,2,\n%W A000001 -3\n', 'A000001') == ['-1','2','-3']


def test_inline_git_bfile_is_retained_and_processed(tmp_path, upstream):
    source = tmp_path / 'source'
    (source / '.gitattributes').write_text('files/** filter=lfs diff=lfs merge=lfs -text\nfiles/A000/b000006.txt -filter -diff -merge\n')
    corpus.git(source, 'add', '--renormalize', '.')
    corpus.git(source, 'add', '.gitattributes')
    corpus.git(source, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
             'commit', '-qm', 'inline b-file')
    corpus.git(source, 'push', '-q', 'origin', 'HEAD')
    assert corpus.prepare(tmp_path, config())['status'] == 'COMPLETE'
    row = results(tmp_path)['A000006']
    assert row['bfile']['storage'] == 'git'
    assert row['raw_path'].startswith('git-bfiles/') and row['eligible100']


def test_auxiliary_bfile_is_fetched_and_independently_hash_verified(tmp_path, upstream):
    source = tmp_path / 'source'
    (source / 'files/A000/b000001-extra.txt').write_bytes(b'0 42\n')
    corpus.git(source, 'add', '.')
    corpus.git(source, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
             'commit', '-qm', 'auxiliary b-file')
    corpus.git(source, 'push', '-q', 'origin', 'HEAD')
    assert corpus.prepare(tmp_path, config())['status'] == 'COMPLETE'
    outcomes = [json.loads(line) for line in (tmp_path / 'corpus/diagnostics/object-outcomes.jsonl').read_text().splitlines()]
    assert len(outcomes) == 6
    extra = next(r for r in outcomes if 'extra' in r['path'])
    assert extra['status'] == 'VERIFIED'
    raw = corpus.object_path(tmp_path / 'corpus/oeisdata.git/lfs/objects', extra['oid'])
    raw.write_bytes(b'0 41\n')
    report = corpus.prepare(tmp_path, config())
    assert report['status'] == 'PARTIAL' and report['counts']['PROCESSED'] == 6
    assert 'objects unavailable or invalid' in report['fetch_error']




def test_wrong_declared_sizes_resume_without_refetch_or_reparse(tmp_path, upstream, monkeypatch):
    """Reproduce a legacy partial inventory while retaining genuine fetched objects."""
    corpus.prepare(tmp_path, config())
    before = results(tmp_path)
    cache = tmp_path / 'corpus'
    # Controlled stale-pointer fixture: only these old BLOCKED rows need repair.
    with sqlite3.connect(cache / 'inventory.sqlite') as db:
        for aid, delta in [('A000001', -100), ('A000006', 100)]:
            db.execute('UPDATE objects SET bytes=bytes+? WHERE path=?',
                       (delta, f'files/{aid[:4]}/b{aid[1:]}.txt'))
            legacy = dict(before[aid], status='BLOCKED', eligible100=False,
                          error='b-file exceeds declared byte allowance')
            legacy.pop('projection_bytes', None); legacy.pop('projections', None)
            db.execute('UPDATE processed SET result=? WHERE aid=?', (json.dumps(legacy), aid))
    real, seen = corpus.inspect_bfile, []
    def inspect(path, *args):
        seen.append(path.name)
        return real(path, *args)
    monkeypatch.setattr(corpus, 'inspect_bfile', inspect)
    def no_transfer(*args, **kwargs):
        pytest.fail('refetched retained source')
    monkeypatch.setattr(corpus.Runner, 'run', no_transfer)
    report = corpus.prepare(tmp_path, config())
    assert report['status'] == 'COMPLETE'
    assert set(seen) == {before[a]['bfile']['oid'] for a in ('A000001','A000006')}
    repaired = results(tmp_path)
    for aid in ('A000001', 'A000006'):
        assert repaired[aid]['eligible100']
        assert repaired[aid]['projections'] == before[aid]['projections']
        assert repaired[aid]['warnings'] == ['declared_size_mismatch_hash_verified']
    assert report['object_warnings']['declared_size_mismatch_hash_verified'] == 2
    seen.clear()
    assert corpus.prepare(tmp_path, config())['status'] == 'COMPLETE'
    assert seen == []


def test_wrong_size_does_not_hide_corrupt_hash_or_actual_budget(tmp_path, upstream):
    corpus.prepare(tmp_path, config())
    row = results(tmp_path)['A000001']
    cache = tmp_path / 'corpus'
    raw = cache / row['raw_path']
    original = raw.read_bytes()
    raw.write_bytes(original + b'# extra bytes do not match pinned hash\n')
    report = corpus.prepare(tmp_path, config())
    assert report['status'] == 'PARTIAL'
    assert 'hash' in results(tmp_path)['A000001']['error']
    outcome = next(json.loads(s) for s in (cache / 'diagnostics/object-outcomes.jsonl').read_text().splitlines()
                   if json.loads(s)['oid'] == row['bfile']['oid'])
    assert outcome['status'] == 'BLOCKED'
    assert outcome['actual_bytes'] == raw.stat().st_size
    assert outcome['sha256'] != 'sha256:' + row['bfile']['oid']
    raw.write_bytes(original)
    with sqlite3.connect(cache / 'inventory.sqlite') as db:
        db.execute('UPDATE objects SET bytes=1')
    report = corpus.prepare(tmp_path, dict(config(), max_source_bytes=100))
    assert report['status'] == 'PARTIAL'
    assert 'actual source' in report['fetch_error']
    assert read(cache / 'diagnostics/source-budget.json')['actual_bytes'] > 100


def test_pinned_value_disagreement_is_explicit_ineligible_exclusion(tmp_path, upstream, monkeypatch):
    source = tmp_path / 'source'
    seq = source / 'seq/A000/A000001.seq'
    seq.write_text(seq.read_text().replace('%S A000001 0,1,2', '%S A000001 0,999,2'))
    corpus.git(source, 'add', '.')
    corpus.git(source, '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
             'commit', '-qm', 'conflicting pinned source values')
    corpus.git(source, 'push', '-q', 'origin', 'HEAD')
    report = corpus.prepare(tmp_path, config())
    assert report['status'] == 'COMPLETE'
    assert report['counts']['EXCLUDED'] == 1 and report['counts']['eligible100'] == 1
    row = results(tmp_path)['A000001']
    assert row['status'] == 'EXCLUDED' and not row['eligible100']
    assert row['reasons'] == ['b-file/main-entry value disagreement']
    assert row['conflict'] == {'count': 1, 'first_index': '-1'}
    assert not {'values','indices','projections'} & row.keys()
    manifest = read(tmp_path / 'corpus/indexed/manifest.json')
    assert [r['record_id'] for r in manifest['records']] == ['OEIS:A000006']
    monkeypatch.setattr(corpus, 'inspect_bfile', lambda *a: pytest.fail('reparsed classified source'))
    assert corpus.prepare(tmp_path, config())['status'] == 'COMPLETE'


def test_unfinished_object_verification_cannot_publish_complete(tmp_path, upstream, monkeypatch):
    def interrupt(*args):
        raise KeyboardInterrupt()
    monkeypatch.setattr(corpus, 'verify_objects', interrupt)
    with pytest.raises(KeyboardInterrupt):
        corpus.prepare(tmp_path, config())
    report = read(tmp_path / 'corpus/diagnostics/result.json')
    assert report['status'] == 'PARTIAL' and not report['objects_verified']
    assert report['counts']['PROCESSED'] == 6
    assert not (tmp_path / 'corpus/indexed/manifest.json').exists()


def test_native_reader_opens_prepared_catalog(tmp_path, upstream):
    from oeis_learn import _native
    report = corpus.prepare(tmp_path, config())
    reader = _native.CatalogReader(str(tmp_path / 'corpus'))
    assert reader.revision == report['snapshot']['commit']
    prompt = json.loads(reader.prompt('A000001'))
    assert prompt['entry'] == 'A000001'
    assert prompt['terms'][0] == ['-2', '0']
