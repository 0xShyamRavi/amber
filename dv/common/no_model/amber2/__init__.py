"""Stands in for the architect's reference model, which is not in this repository. It can be imported, but every use of it raises
NoModel, so a test that needs the model fails instead of passing without it. `run.py --no-model` skips those tests by name."""
import importlib.abc, importlib.machinery, sys, types


class NoModel(Exception):
    pass


class Absent:
    def __init__(self, name): self.__dict__["_n"] = name
    def _no(self, *a, **k):
        print("NO MODEL:", self._n, flush=True)                          # runner.py fails the test on this line, even if someone catches the error
        raise NoModel(f"{self._n} needs the reference model (set AMBER_MODEL)")
    def __getattr__(self, k):
        if k.startswith("__"): raise AttributeError(k)
        return Absent(f"{self._n}.{k}")
    __call__ = __iter__ = __len__ = __getitem__ = __setattr__ = __index__ = __eq__ = __bool__ = __mro_entries__ = _no
    __hash__ = None


class Module(types.ModuleType):
    def __getattr__(self, k):
        if k.startswith("__"): raise AttributeError(k)
        return Absent(f"{self.__name__}.{k}")


class Finder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, name, path=None, target=None):
        if name.startswith("amber2."): return importlib.machinery.ModuleSpec(name, self, is_package=True)
    def create_module(self, spec): return Module(spec.name)
    def exec_module(self, m): pass


sys.meta_path.insert(0, Finder())
def __getattr__(k):
    if k.startswith("__"): raise AttributeError(k)
    return Absent(f"amber2.{k}")
