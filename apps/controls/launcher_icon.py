"""User-initiated Android home-screen shortcut for the training app.

This is not a replacement for the installed APK launcher resource.
The shortcut uses a stable ID so a later signed OTA can refresh its image.
"""
import base64
import os
import tempfile

SHORTCUT_ID = "nmdp-training-home"
SHORT_LABEL = "الهيئة - تجريبي"
LONG_LABEL = "منصة الهيئة العليا للأدوية - نموذج تجريبي"


def refresh_home_icon(logo):
    from java import jclass
    from .identity import symbol
    from .permit_layout import header_logo

    activity = jclass("org.beeware.android.MainActivity").singletonThis
    if activity is None:
        return "unavailable"
    context = activity.getApplicationContext()
    manager = context.getSystemService("shortcut")
    if manager is None:
        return "unavailable"
    # Accept only the existing validated identity image, with the bundled logo
    # as a fallback. Never take an arbitrary path or URL from the request.
    _, data, _ = header_logo(logo)
    if data is None:
        _, data, _ = header_logo(symbol())
    if data is None:
        return "no_logo"
    cache = str(context.getCacheDir().getAbsolutePath())
    fd, path = tempfile.mkstemp(prefix="nmdp-icon-", suffix=".img", dir=cache)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(data)
        bitmap = jclass("android.graphics.BitmapFactory").decodeFile(path)
        if bitmap is None:
            return "no_logo"
        # Fit within the platform's recommended limit.
        w, h = bitmap.getWidth(), bitmap.getHeight()
        limit = min(192, manager.getIconMaxWidth(), manager.getIconMaxHeight())
        if not w or not h or limit < 1:
            return "unavailable"
        factor = min(1.0, limit / max(w, h))
        if factor < 1.0:
            bitmap = jclass("android.graphics.Bitmap").createScaledBitmap(
                bitmap, max(1, round(w * factor)), max(1, round(h * factor)), True)
        icon = jclass("android.graphics.drawable.Icon").createWithBitmap(bitmap)
        intent = context.getPackageManager().getLaunchIntentForPackage(context.getPackageName())
        if intent is None:
            return "unavailable"
        builder = jclass("android.content.pm.ShortcutInfo$Builder")(context, SHORTCUT_ID)
        builder.setShortLabel(SHORT_LABEL)
        builder.setLongLabel(LONG_LABEL)
        builder.setIcon(icon)
        builder.setIntent(intent)
        shortcut = builder.build()
        existing = manager.getPinnedShortcuts()
        if any(str(existing.get(i).getId()) == SHORTCUT_ID for i in range(existing.size())):
            items = jclass("java.util.ArrayList")()
            items.add(shortcut)
            return "updated" if manager.updateShortcuts(items) else "retry"
        if not manager.isRequestPinShortcutSupported():
            return "unsupported"
        # True means the launcher accepted the request, not that the user
        # accepted the home-screen prompt.
        return "requested" if manager.requestPinShortcut(shortcut, None) else "retry"
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
