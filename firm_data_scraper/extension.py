import zipfile
import os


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
        "minimum_chrome_version":"22.0.0"
    }
    """

    background_js = """
    var config = {
            mode: "fixed_servers",
            rules: {
              singleProxy: {
                scheme: "http",
                host: "%s",
                port: parseInt(%s)
              },
              bypassList: ["localhost"]
            }
          };
    chrome.proxy.settings.set({value: config, scope: "regular"}, function() {});
    function callbackFn(details) {
        return {
            authCredentials: {
                username: "%s",
                password: "%s"
            }
        };
    }
    chrome.webRequest.onAuthRequired.addListener(
                callbackFn,
                {urls: ["<all_urls>"]},
                ['blocking']
    );
    """ % (
        endpoint,
        port,
        username,
        password,
    )

    extension = "proxies_extension.zip"

    # Stelle sicher, dass der Dateiname korrekt ist und keine Fehler beim Schreiben auftreten
    try:
        with zipfile.ZipFile(extension, "w") as zp:
            zp.writestr("manifest.json", manifest_json)
            zp.writestr("background.js", background_js)
    except Exception as e:
        print(f"Fehler beim Erstellen der ZIP-Datei: {e}")
        return None

    # Überprüfe, ob die Datei tatsächlich eine gültige ZIP-Datei ist
    if not zipfile.is_zipfile(extension):
        print("Die erstellte Datei ist keine gültige ZIP-Datei.")
        return None

    return os.path.abspath(extension)
