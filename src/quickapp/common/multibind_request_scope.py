from typing import TypeVar

from fastapi_injector import RequestScope
from injector import Provider, Scope, ScopeDecorator

T = TypeVar("T")


class _MultibindRequestScope(Scope):
    """``request_scope`` that also works on the elements of a multibinding.

    ``injector`` resolves the scope of a multibinding element in the multibinding's own child
    binder, which builds a second ``RequestScope`` there. The request middleware only registers
    requests with the application's ``RequestScope``, so the second one fails with ``KeyError``
    (fastapi-injector issue #50). This scope holds no state and passes each lookup to the
    application's ``RequestScope``, so an element is cached and released with the request like
    any other request-scoped object.
    """

    def get(self, key: type[T], provider: Provider[T]) -> Provider[T]:
        return self.injector.get(RequestScope).get(key, provider)


multibind_request_scope = ScopeDecorator(_MultibindRequestScope)
"""Use instead of ``request_scope`` on a ``@multiprovider``: its result is built once per request.

Only for contributions that cannot change during the request (built from the app config or the
request's credentials), not for ones that read the messages or a context an initializer fills.
"""
