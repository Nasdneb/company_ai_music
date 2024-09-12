import zipfile
import os
import stat
import logging
import tempfile

# Globale Variable für den Pfad zur Proxy-Erweiterung
proxy_extension_path = None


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

    # Erstelle die Datei nur einmalig beim Skriptstart
    global proxy_extension_path
    if proxy_extension_path is not None:
        # Datei wurde bereits erstellt und kann wiederverwendet werden
        logging.info(f"Proxy-Erweiterung wird wiederverwendet: {proxy_extension_path}")
        return proxy_extension_path

    temp_dir = tempfile.gettempdir()
    extension_path = os.path.join(temp_dir, "proxies_extension.zip")

    try:
        # Erstelle die ZIP-Datei nur, wenn sie noch nicht existiert
        if not os.path.exists(extension_path):
            with zipfile.ZipFile(extension_path, "w", zipfile.ZIP_DEFLATED) as zp:
                zp.writestr("manifest.json", manifest_json)
                zp.writestr("background.js", background_js)

            # Setze die Berechtigungen für die Datei.
            os.chmod(
                extension_path,
                stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH,
            )

            # Verifiziere, dass die Datei korrekt erstellt wurde.
            if os.path.exists(extension_path):
                logging.info(
                    f"Proxy-Erweiterung erfolgreich erstellt: {extension_path}"
                )
                proxy_extension_path = extension_path  # Speichere den Pfad global
            else:
                logging.error("Die Proxy-Erweiterung wurde nicht korrekt erstellt.")
                return None
        else:
            proxy_extension_path = extension_path
            logging.info(f"Vorhandene Proxy-Erweiterung gefunden: {extension_path}")

        return proxy_extension_path
    except Exception as e:
        logging.error(f"Fehler beim Erstellen der Proxy-Erweiterung: {e}")
        return None
