import requests

url = "http://34.131.182.113/api/dcim/sites/"

payload = {}
headers = {
  'Authorization': 'Bearer REDACTED-REVOKED-TOKEN'
}

response = requests.request("GET", url, headers=headers, data=payload)

print(response.text)
