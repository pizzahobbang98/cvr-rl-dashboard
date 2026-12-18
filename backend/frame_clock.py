def frame_at_or_before(frames,step):
    """A future observation never replaces an unobserved past state."""
    return max((f for f in frames if f['step']<=step),key=lambda f:f['step'],default=None)
