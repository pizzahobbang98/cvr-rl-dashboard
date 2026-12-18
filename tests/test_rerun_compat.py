"""Keep recorded scenes usable across the two supported SDK layouts."""
import builtins
import runpy
from pathlib import Path
from types import SimpleNamespace

import pytest

MODULE = Path(__file__).resolve().parents[1] / 'backend' / 'rerun_compat.py'


def load(monkeypatch, missing=None):
    original = builtins.__import__
    def provider(name, *args, **kwargs):
        if name == 'rerun.chunk' and missing:
            raise ModuleNotFoundError(name=missing)
        if name in ('rerun.chunk','rerun.experimental'):
            return SimpleNamespace(RrdReader=name)
        return original(name, *args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(builtins, '__import__', provider)
        return runpy.run_path(str(MODULE))


def test_layouts_use_only_supported_options(monkeypatch):
    stable = load(monkeypatch)
    legacy = load(monkeypatch, 'rerun.chunk')
    assert stable['RrdReader']=='rerun.chunk'
    assert legacy['RrdReader']=='rerun.experimental'
    assert stable['spatial_view'](lambda name,titlebar=True:(name,titlebar),name='scene')==('scene',False)
    assert legacy['spatial_view'](lambda name:name,name='scene')=='scene'


def test_missing_sdk_dependency_is_not_masked(monkeypatch):
    with pytest.raises(ModuleNotFoundError) as exc:
        load(monkeypatch,'broken_dependency')
    assert exc.value.name=='broken_dependency'
