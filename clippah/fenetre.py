"""Fenêtre Windows de ``Clippah.exe`` : l'interface dans WebView2, avec pywebview.

``python interface.py`` n'utilise pas ce module : pywebview reste facultatif.
"""

from __future__ import annotations

from collections.abc import Callable
import contextlib
import ctypes
from ctypes import wintypes
from pathlib import Path
import threading
import time
from typing import Any
import winreg

TAILLE = (1400, 900)
TAILLE_MINI = (900, 600)
WEBVIEW2 = (
    "Clippah a besoin de WebView2, un composant gratuit de Microsoft. Installe "
    "« Evergreen Bootstrapper » depuis "
    "https://developer.microsoft.com/microsoft-edge/webview2/, puis relance Clippah."
)
_CLE_WEBVIEW2 = (
    r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
)
# La page Export enregistre les corrections en attente sur cet événement.
_ENREGISTRER = "window.dispatchEvent(new Event('beforeunload', {cancelable: true}))"

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.CreateMutexW.restype = wintypes.HANDLE
_kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
_kernel32.CreateEventW.argtypes = [
    wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR
]
_kernel32.CreateEventW.restype = wintypes.HANDLE
_kernel32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.OpenEventW.restype = wintypes.HANDLE
_kernel32.SetEvent.argtypes = [wintypes.HANDLE]
_kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_kernel32.WaitForSingleObject.restype = wintypes.DWORD
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
for _fonction in (_user32.IsIconic, _user32.SetForegroundWindow):
    _fonction.argtypes = [wintypes.HWND]
_user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]

_EVENT_MODIFY_STATE = 0x0002
_INFINI = 0xFFFFFFFF
_SW_RESTORE = 9


def webview2_present() -> bool:
    """Sans WebView2, pywebview prendrait Internet Explorer : on vérifie avant."""
    for racine, chemin in (
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\WOW6432Node\{_CLE_WEBVIEW2}"),
        (winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\{_CLE_WEBVIEW2}"),
        (winreg.HKEY_CURRENT_USER, rf"SOFTWARE\{_CLE_WEBVIEW2}"),
    ):
        try:
            with winreg.OpenKey(racine, chemin) as cle:
                if winreg.QueryValueEx(cle, "pv")[0] not in ("", "0.0.0.0"):
                    return True
        except OSError:
            continue
    return False


def _verrou_demarrage() -> int:
    return _kernel32.CreateMutexW(None, False, r"Local\Clippah-demarrage")


@contextlib.contextmanager
def demarrage_seul():
    """Deux doubles-clics rapprochés démarrent l'un après l'autre."""
    verrou = _verrou_demarrage()
    _kernel32.WaitForSingleObject(verrou, 30_000)
    try:
        yield
    finally:
        _kernel32.ReleaseMutex(verrou)
        _kernel32.CloseHandle(verrou)


def _nom_signal(port: int) -> str:
    return rf"Local\Clippah-fenetre-{port}"


def montrer_existante(port: int) -> bool:
    """Ramène devant la fenêtre déjà ouverte sur ce port, s'il y en a une."""
    signal = _kernel32.OpenEventW(_EVENT_MODIFY_STATE, False, _nom_signal(port))
    if not signal:
        return False
    # Seul le programme lancé par la personne peut céder le premier plan.
    _user32.AllowSetForegroundWindow(0xFFFFFFFF)
    _kernel32.SetEvent(signal)
    _kernel32.CloseHandle(signal)
    return True


class Fenetre:
    """À créer pendant ``demarrage_seul`` ; ``ouvrir`` bloque jusqu'à la fermeture."""

    def __init__(self, titre: str, port: int, travail: Callable[[], str | None]) -> None:
        self.titre = titre
        self.adresse = f"http://127.0.0.1:{port}"
        self.travail = travail
        self._signal = _kernel32.CreateEventW(None, False, False, _nom_signal(port))
        self._erreur: str | None = None
        self._fermeture_prete = False
        self._fermeture_lancee = False
        self._avant_plein_ecran: tuple[Any, Any, Any] | None = None

    def ouvrir(self, stockage: Path) -> None:
        import webview

        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.settings["ALLOW_FILE_URLS"] = False
        self._page = webview.create_window(
            self.titre,
            self.adresse,
            width=TAILLE[0],
            height=TAILLE[1],
            min_size=TAILLE_MINI,
            text_select=True,
            zoomable=True,
            localization={"windows.fileFilter.allFiles": "Tous les fichiers"},
        )
        self._page.events.before_show += self._preparer
        stockage.mkdir(parents=True, exist_ok=True)
        webview.start(
            gui="edgechromium", private_mode=False, storage_path=str(stockage)
        )
        if self._erreur:
            raise RuntimeError(self._erreur)

    def _preparer(self) -> None:
        """Dans le fil de la fenêtre, juste avant son affichage."""
        import System.Windows.Forms as WinForms
        from System.Drawing import Size

        self._formes = WinForms
        self._forme = forme = self._page.native
        ecran = WinForms.Screen.FromControl(forme).WorkingArea
        forme.MinimumSize = Size(
            min(forme.MinimumSize.Width, ecran.Width),
            min(forme.MinimumSize.Height, ecran.Height),
        )
        forme.Size = Size(
            min(forme.Width, ecran.Width), min(forme.Height, ecran.Height)
        )
        forme.FormClosing += self._fermer
        forme.webview.CoreWebView2InitializationCompleted += self._moteur_pret
        threading.Thread(
            target=self._attendre_signal, args=(forme.Handle.ToInt64(),), daemon=True
        ).start()

    def _moteur_pret(self, moteur: Any, resultat: Any) -> None:
        if not resultat.IsSuccess:
            self._erreur = f"WebView2 ne démarre pas. {WEBVIEW2}"
            print(resultat.InitializationException)
            self._fermeture_prete = True
            self._forme.Close()
            return
        moteur.CoreWebView2.ContainsFullScreenElementChanged += (
            lambda page, _: self._plein_ecran(page.ContainsFullScreenElement)
        )

    def _plein_ecran(self, actif: bool) -> None:
        """La page ne remplit que la fenêtre : la fenêtre remplit l'écran."""
        forme = self._forme
        etats = self._formes.FormWindowState
        if actif and self._avant_plein_ecran is None:
            etat = forme.WindowState
            forme.WindowState = etats.Normal
            self._avant_plein_ecran = (etat, forme.FormBorderStyle, forme.Bounds)
            ecran = self._formes.Screen.FromControl(forme).Bounds
            forme.FormBorderStyle = getattr(self._formes.FormBorderStyle, "None")
            forme.Bounds = ecran
        elif not actif and self._avant_plein_ecran is not None:
            etat, bordure, place = self._avant_plein_ecran
            self._avant_plein_ecran = None
            forme.FormBorderStyle = bordure
            forme.Bounds = place
            forme.WindowState = etat

    def _attendre_signal(self, fenetre: int) -> None:
        while _kernel32.WaitForSingleObject(self._signal, _INFINI) == 0:
            if _user32.IsIconic(fenetre):
                _user32.ShowWindow(fenetre, _SW_RESTORE)
            _user32.SetForegroundWindow(fenetre)

    def _fermer(self, _forme: Any, args: Any) -> None:
        arret_windows = args.CloseReason == self._formes.CloseReason.WindowsShutDown
        if self._fermeture_prete or arret_windows:
            return
        args.Cancel = True
        if self._fermeture_lancee:
            return
        self._fermeture_lancee = True
        travail = self.travail()
        if travail is not None:
            reponse = self._formes.MessageBox.Show(
                self._forme,
                f"{travail}\n\nSi tu fermes Clippah, ce travail s'arrête. "
                "Fermer quand même ?",
                self.titre,
                self._formes.MessageBoxButtons.YesNo,
                self._formes.MessageBoxIcon.Warning,
                self._formes.MessageBoxDefaultButton.Button2,
            )
            if reponse != self._formes.DialogResult.Yes:
                self._fermeture_lancee = False
                return
        with contextlib.suppress(Exception):
            # Échoue si la page n'est pas encore prête : rien à enregistrer.
            self._forme.webview.ExecuteScriptAsync(_ENREGISTRER)
        self._forme.Hide()
        threading.Thread(target=self._finir, daemon=True).start()

    def _finir(self) -> None:
        # Gardé jusqu'à la fin du programme : un double-clic pendant la fermeture
        # attend, puis ouvre un nouveau Clippah.
        _kernel32.WaitForSingleObject(_verrou_demarrage(), 30_000)
        # Le temps que la page envoie sa dernière correction.
        time.sleep(0.5)
        self._fermeture_prete = True
        self._page.destroy()
        threading.Event().wait()
