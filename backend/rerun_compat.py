"""Load the optional recording reader only where RRD processing is requested."""

from inspect import signature

try:
    from rerun.chunk import RrdReader
except ModuleNotFoundError as exc:
    if exc.name != 'rerun.chunk':
        raise
    # The 0.37 SDK shipped this reader in its experimental namespace.
    from rerun.experimental import RrdReader


def spatial_view(view_type, **options):
    """Keep 0.39's compact layout without passing new keywords to 0.37."""
    if 'titlebar' in signature(view_type).parameters:
        options['titlebar'] = False
    return view_type(**options)


__all__ = ['RrdReader', 'spatial_view']
