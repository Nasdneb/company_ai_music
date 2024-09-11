import requests

url = "https://gelbeseiten.de"
username = "spvl9pit6c"
password = "mPmj3S1u7c2qSGa~bb"
proxy = f"https://{username}:{password}@de.smartproxy.com:20000"
result = requests.get(url, proxies={"http": proxy, "https": proxy})
print(result.text)
