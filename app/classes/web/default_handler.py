import logging

from app.classes.web.base_handler import BaseHandler

logger = logging.getLogger(__name__)


class DefaultHandler(BaseHandler):
    # These handlers only redirect or return a fixed 404, so a missing XSRF
    # token must not prevent them from answering for any HTTP method.
    def check_xsrf_cookie(self):
        pass

    # Override prepare() instead of get() to cover all possible HTTP methods.
    def prepare(self, page=None):  # pylint: disable=arguments-differ
        self.redirect("/mallard/")


class FallbackHandler(BaseHandler):
    """Minimal 404 handler for any unmatched, non-API route."""

    def check_xsrf_cookie(self):
        pass

    def prepare(self):  # pylint: disable=arguments-differ
        self.finish_json(404, {"status": "error", "error": "NOT_FOUND"})
