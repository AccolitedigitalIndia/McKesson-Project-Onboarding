"""Legal documents (terms, privacy notice) shown on the portal's own pages.

Author: Mehzabeen Malik

The text is not stored here: each document is read from a content source the
deployment is configured with (`config.py`), parsed into sections and
sanitised to an allow-list, then cached (`service.py`). McKesson.com is the
source today; a CMS or database source only has to implement
`LegalContentSource` (`sources.py`) and be registered in `service.SOURCES`.
"""

from app.legal.service import LegalContentUnavailable, get_legal_document

__all__ = ["LegalContentUnavailable", "get_legal_document"]
