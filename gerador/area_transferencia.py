"""Área de transferência do Windows gravada direto pela API do sistema (sem passar pelo Qt).

O e-mail vai em dois formatos:
- "HTML Format" (CF_HTML) no mesmo formato que os navegadores e o Office gravam: documento completo
  com <html><body>, marcadores de fragmento e cabeçalho com as posições em bytes;
- CF_UNICODETEXT, o texto puro (usado por quem não aceita formatação).

Os dados são entregues na hora (SetClipboardData), então continuam disponíveis mesmo que o programa
seja fechado antes de colar.
"""
import sys
import time

_CABECALHO = ("Version:0.9\r\nStartHTML:{:010d}\r\nEndHTML:{:010d}\r\n"
              "StartFragment:{:010d}\r\nEndFragment:{:010d}\r\nSourceURL:about:blank\r\n")
_ANTES = '<html><head><meta charset="utf-8"></head><body>\r\n<!--StartFragment-->'
_DEPOIS = "<!--EndFragment-->\r\n</body></html>"


def montar_cf_html(fragmento: str) -> bytes:
    """Monta o conteúdo do formato "HTML Format". As posições são em bytes UTF-8."""
    tam_cab = len(_CABECALHO.format(0, 0, 0, 0).encode("ascii"))
    antes, frag, depois = _ANTES.encode(), fragmento.encode("utf-8"), _DEPOIS.encode()
    ini_html = tam_cab
    ini_frag = ini_html + len(antes)
    fim_frag = ini_frag + len(frag)
    fim_html = fim_frag + len(depois)
    return _CABECALHO.format(ini_html, fim_html, ini_frag, fim_frag).encode("ascii") + antes + frag + depois


def disponivel() -> bool:
    return sys.platform == "win32"


def copiar(html_fragmento: str, texto: str) -> None:
    """Grava HTML + texto na área de transferência do Windows. Levanta OSError se não conseguir."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    # Tipos explícitos: sem eles o ctypes corta ponteiros de 64 bits.
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterClipboardFormatW.restype = wintypes.UINT
    GMEM_MOVEABLE, CF_UNICODETEXT = 0x0002, 13

    def bloco(dados: bytes):
        h = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(dados))
        if not h:
            raise ctypes.WinError(ctypes.get_last_error())
        ptr = kernel32.GlobalLock(h)
        ctypes.memmove(ptr, dados, len(dados))
        kernel32.GlobalUnlock(h)
        return h

    formatos = [
        (user32.RegisterClipboardFormatW("HTML Format"), montar_cf_html(html_fragmento) + b"\0"),
        (CF_UNICODETEXT, texto.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-16-le") + b"\0\0"),
    ]
    for _ in range(10):                      # outro programa pode estar com a área de transferência aberta
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        raise OSError("A área de transferência está em uso por outro programa. Tente de novo.")
    try:
        user32.EmptyClipboard()
        for fmt, dados in formatos:
            h = bloco(dados)
            if not user32.SetClipboardData(fmt, h):
                kernel32.GlobalFree(h)
                raise ctypes.WinError(ctypes.get_last_error())
            # depois de SetClipboardData o bloco pertence ao Windows: não liberar
    finally:
        user32.CloseClipboard()
