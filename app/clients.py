"""LS증권 OPEN API와 KRX OPEN API 호출. 조회 TR만 부르고 주문 TR은 막아 둔다."""
import time

import requests

ORDER_PREFIXES = ("CFOAT", "CSPAT", "CCENT", "COSAT")


class LSClient:
    def __init__(self, key, secret, cfg):
        self.key, self.secret, self.cfg = key, secret, cfg
        self.base = cfg["base"]
        self.token = None
        self.last = 0.0

    def auth(self):
        r = requests.post(
            self.base + self.cfg["paths"]["token"],
            headers={"content-type": "application/x-www-form-urlencoded"},
            data={"grant_type": "client_credentials", "appkey": self.key,
                  "appsecretkey": self.secret, "scope": "oob"},
            timeout=20,
        )
        r.raise_for_status()
        self.token = r.json()["access_token"]

    def tr(self, path_key, tr_cd, body, cont="N", cont_key=""):
        if tr_cd.upper().startswith(ORDER_PREFIXES):
            raise RuntimeError("주문 TR은 이 프로그램에서 쓸 수 없어요.")
        if not self.token:
            self.auth()
        last_err = None
        for attempt in range(3):
            wait = 1.1 - (time.time() - self.last)
            if wait > 0:
                time.sleep(wait)
            try:
                r = requests.post(
                    self.base + self.cfg["paths"][path_key],
                    headers={"content-type": "application/json; charset=utf-8",
                             "authorization": "Bearer " + self.token,
                             "tr_cd": tr_cd, "tr_cont": cont, "tr_cont_key": cont_key},
                    json=body, timeout=30,
                )
                self.last = time.time()
                if r.status_code != 200:
                    raise RuntimeError(f"{tr_cd} HTTP {r.status_code}: {r.text[:200]}")
                j = r.json()
                code = str(j.get("rsp_cd", "00000"))
                if not code.startswith("0"):
                    raise RuntimeError(f"{tr_cd} {code} {j.get('rsp_msg')}")
                return j
            except Exception as e:  # noqa: BLE001
                last_err = e
                if attempt < 2:
                    time.sleep(30)
        raise last_err


class KRXClient:
    def __init__(self, key, cfg):
        self.key, self.cfg = key, cfg

    def get(self, path_key, basdd):
        last_err = None
        for attempt in range(3):
            try:
                r = requests.get(f"{self.cfg['base']}/{self.cfg[path_key]}",
                                 params={"basDd": basdd}, headers={"AUTH_KEY": self.key}, timeout=30)
                r.raise_for_status()
                return r.json().get("OutBlock_1", [])
            except Exception as e:  # noqa: BLE001
                last_err = e
                if attempt < 2:
                    time.sleep(30)
        raise last_err
