"""Django project configuration package."""
from __future__ import annotations

import sys


def _patch_django_context_copy_for_py314() -> None:
    """Fix Django 5.1 BaseContext.__copy__ on Python 3.14+ where copy(super()) fails."""
    if sys.version_info < (3, 14):
        return
    try:
        from django.template.context import BaseContext

        def _safe_base_context_copy(self):
            duplicate = self.__class__.__new__(self.__class__)
            duplicate.__dict__.update(self.__dict__)
            duplicate.dicts = self.dicts[:]
            return duplicate

        BaseContext.__copy__ = _safe_base_context_copy
    except Exception:
        pass


_patch_django_context_copy_for_py314()
