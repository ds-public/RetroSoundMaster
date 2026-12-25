"""画面の設定。すべてのプロジェクトに共通で、ツールのフォルダの .system に保存する。"""

import sys
from pathlib import Path

from PySide6.QtCore import QSettings

from retro_sound_master.system_folder import redirected, system_folder

NAME = "RetroSoundMaster"


def former() -> QSettings:
    """以前の保存先（Windows ではレジストリ）。"""
    store = QSettings(NAME, NAME)
    store.setFallbacksEnabled(False)
    return store


def preferences() -> QSettings:
    store = QSettings(str(system_folder() / "Settings.ini"), QSettings.Format.IniFormat)
    # Qt は、読むために開くだけでもレジストリのキーを作るため、残っているときだけ開く
    if not redirected() and (sys.platform != "win32" or key_exists(f"Software\\{NAME}")):
        move(store, former())
    return store


def move(store: QSettings, old: QSettings) -> None:
    """以前の設定を移し、書けたことを確かめてから元を消す。新しい側にある値を優先する。"""
    keys = old.allKeys()
    if keys:
        for key in keys:
            if not store.contains(key):
                store.setValue(key, old.value(key))
        store.sync()
        if store.status() != QSettings.Status.NoError or not Path(store.fileName()).is_file():
            return  # 書けなければ残し、次の起動でやり直す
        old.clear()
        old.sync()
    del old  # Qt が開いているキーを閉じてから消す
    if sys.platform == "win32":
        delete_key(f"Software\\{NAME}\\{NAME}")
        delete_key(f"Software\\{NAME}")


def key_exists(path: str) -> bool:
    import winreg

    try:
        winreg.OpenKey(winreg.HKEY_CURRENT_USER, path).Close()
    except OSError:
        return False
    return True


def delete_key(path: str) -> None:
    """空になったレジストリのキーを消す。ほかのものが残っていれば、消さない。"""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            if any(winreg.QueryInfoKey(key)[:2]):
                return
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
    except OSError:
        pass
