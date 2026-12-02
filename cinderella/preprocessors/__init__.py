from .einvoice import Einvoice
from .richart import Richart
from .esun import ESun
from .ctbc import CTBC


def get_preprocessor_classes():
    preprocessors = {
        Einvoice.source_name: Einvoice,
        Richart.source_name: Richart,
        ESun.source_name: ESun,
        CTBC.source_name: CTBC,
    }

    return preprocessors
