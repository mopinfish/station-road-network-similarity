"""Collect the published synthetic checks with the standard pytest command."""
from paper1 import walk_park_measure, walk_park_rules, walk_region
import pytest

cases = [f for mod in (walk_region, walk_park_rules, walk_park_measure)
         for name, f in vars(mod).items() if name.startswith('test_') and callable(f)]

@pytest.mark.parametrize('case', cases, ids=lambda f: f.__name__)
def test_synthetic(case):
    case()

def test_structure_table():
    table = walk_park_rules.load_structure_table(
        'data/walk/park_structure_walk.tsv', expected_sha256=walk_park_measure.TABLE_SHA256)
    assert len(table) == 1540


def test_batch_index():
    from pathlib import Path
    from paper1 import walk_park_batch as batch
    data = Path('data/walk')
    _, ids = batch.load_references(data)
    digest, members, size = batch.load_manifest(data / 'park_inputs.json', ids)
    assert len(members) == 615 and size == 107305104
    assert digest == '8c86a3bed584bca705d1a012b2a460f34884b6f76b134f67fe5d91ae2a1c74c5'
    with pytest.raises(batch.BatchError):
        batch.load_manifest(data / 'park_inputs.json', ids - {'1130103'})


def test_batch_missing_and_nan():
    from paper1 import walk_park_batch as batch
    comp = batch.Comparison()
    ref = dict.fromkeys(batch.FEATURES)
    comp.values('1130103', 'base', None, ref)
    assert comp.mismatches == 0
    ref[batch.FEATURES[0]] = 1.
    comp.values('1130103', 'base', None, ref)
    assert comp.mismatches == 1
    actual = ref.copy()
    actual[batch.FEATURES[0]] = float('nan')
    comp.values('1130103', 'base', actual, ref)
    assert comp.mismatches == 2
