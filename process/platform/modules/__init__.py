from process.platform.modules.first_slice import first_slice_modules
from process.platform.modules.domain_modules import domain_modules


def default_modules():
    return [
        *first_slice_modules(),
        *domain_modules(),
    ]


__all__ = ["default_modules", "first_slice_modules", "domain_modules"]
