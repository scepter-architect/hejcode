
from dataclasses import dataclass


@dataclass
class ScrollbarState:

	total: int
	viewport: int
	offset: int
	track_h: int
