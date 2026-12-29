from .search import (
    QUERY_ONLY_NAMES, BagheeraSearcher, EvaluateExpression, _get_evaluator, search_folder,
    unknown_properties, unknown_query_properties, wrong_having_values,
    wrong_query_values
)


def search(query, main_options=None, search_opts=None):
    """Simplified interface for the library."""
    if main_options is None:
        main_options = {}
    if search_opts is None:
        search_opts = {}
    bs = BagheeraSearcher()
    return bs.search(query, main_options, search_opts)


def create_evaluator(expression):
    """Utility function to create an evaluator for a given expression."""
    return _get_evaluator().compile(expression)
