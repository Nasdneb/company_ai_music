import zipfile
import os
import stat
import logging


def proxies(username, password, endpoint, port):
    manifest_json = """
    {
        "version": "1.0.0",
        "manifest_version": 2,
        "name": "Proxies",
        "permissions": [
            "proxy",
            "tabs",
            "unlimitedStorage",
            "storage",
            "<all_urls>",
            "webRequest",
            "webRequestBlocking"
        ],
        "background": {
            "scripts": ["background.js"]
        },
        "minimum_chrome_version": "22.0.0"
    }
    """

    background_js = f"""
    var config = {{
            mode: "fixed_servers",
            rules: {{
              singleProxy: {{
                scheme: "http",
                host: "{endpoint}",
                port: parseInt({port})
              }},
              bypassList: ["localhost"]
            }}
          }};
    chrome.proxy.settings.set({{value: config, scope: "regular"}}, function() {{}});
    function callbackFn(details) {{
        return {{
            authCredentials: {{
                username: "{username}",
                password: "{password}"
            }}
        }};
    }}
    chrome.webRequest.onAuthRequired.addListener(
                callbackFn,
                {{urls: ["<all_urls>"]}},
                ['blocking']
    );
    """

    extension_path = "proxies_extension.zip"

    try:
        # Lösche die bestehende Datei, falls vorhanden, um sicherzustellen, dass sie neu erstellt wird.
        if os.path.exists(extension_path):
            os.remove(extension_path)

        # Erstelle die ZIP-Datei korrekt.
        with zipfile.ZipFile(extension_path, "w", zipfile.ZIP_DEFLATED) as zp:
            zp.writestr("manifest.json", manifest_json)
            zp.writestr("background.js", background_js)

        # Setze die Berechtigungen für die Datei auf 644 (Lesen und Schreiben für den Besitzer, Lesen für andere).
        os.chmod(
            extension_path, stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH
        )

        # Verifiziere, dass die Datei korrekt erstellt wurde und die richtigen Berechtigungen hat.
        if os.path.exists(extension_path):
            logging.info(f"Proxy-Erweiterung erfolgreich erstellt: {extension_path}")
            return extension_path
        else:
            logging.error("Die Proxy-Erweiterung wurde nicht korrekt erstellt.")
            return None
    except Exception as e:
        logging.error(f"Fehler beim Erstellen der Proxy-Erweiterung: {e}")
        return None
