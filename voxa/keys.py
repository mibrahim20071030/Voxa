"""API keys for the cloud models, kept in Windows Credential Manager."""
from voxa.types import VoxaError

SERVICE = "Voxa"


class KeyStore:
    """`backend` has the `keyring` package's get_password, set_password and delete_password."""

    def __init__(self, backend=None):
        self._backend = backend

    def get(self, provider: str) -> str | None:
        return self._run("get_password", provider)

    def set(self, provider: str, key: str) -> None:
        key = key.strip()  # copying a key often takes a space or line break along
        if not key:
            raise VoxaError("The API key is empty, so paste it again.")
        self._run("set_password", provider, key)

    def delete(self, provider: str) -> None:
        if self.get(provider) is not None:
            self._run("delete_password", provider)

    def _run(self, action: str, *arguments: str) -> str | None:
        self._backend = self._backend or windows_backend()
        try:
            return getattr(self._backend, action)(SERVICE, *arguments)
        except Exception:  # noqa: BLE001 - Windows errors come in several types, and their text could hold the key
            failed = True
        if failed:  # raised out here, so the original error is not attached
            raise VoxaError("Windows Credential Manager did not answer, so restart Voxa and try again.")


def windows_backend():
    """Credential Manager itself. `keyring.get_keyring()` could pick another store, even a plain-text file."""
    try:
        from keyring.backends.Windows import WinVaultKeyring
        usable = WinVaultKeyring.viable
    except ImportError:
        usable = False
    if not usable:
        raise VoxaError("Voxa can only keep API keys in Windows Credential Manager, which is missing here.")
    backend = WinVaultKeyring()
    backend.persist = "local machine"  # the default lets a company network copy the key to other computers
    return backend
