class TaskCancelled(Exception):
    """Cooperative cancellation; partial results must not be published."""
