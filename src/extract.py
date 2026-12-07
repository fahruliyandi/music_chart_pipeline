import requests
import time
import random

TIMEOUT_SECOND = 60
DELAY_REQ_SECONDS = 1.0
BASE_URL = "https://rss.marketingtools.apple.com/api/v2/"
MAX_ATTEMPT = 3
BASE_DELAY = 2
MAX_LIMIT = 100


class AppleMusicRetryableError(Exception):
    pass


class AppleMusicFatalError(Exception):
    pass


def _as_list(x) -> list:
    if not x:
        return []
    return x if isinstance(x, list) else [x]


_last_request = 0.0


def _throttle() -> None:
    global _last_request
    delay = DELAY_REQ_SECONDS - (time.monotonic() - _last_request)
    if delay > 0:
        time.sleep(delay)
    _last_request = time.monotonic()


def fetch(region: str, limit: int) -> dict:

    if limit > MAX_LIMIT or limit <= 0:
        raise AppleMusicFatalError(f"{region} : Limit is invalid :{limit}")

    _throttle()

    try:
        res = requests.get(
            BASE_URL + f"{region}/music/most-played/{limit}/songs.json",
            timeout=TIMEOUT_SECOND,
        )
    except (requests.ConnectionError, requests.Timeout) as e:
        raise AppleMusicRetryableError(
            f"{region} Error connection get : {type(e).__name__}"
        ) from e

    if res.status_code >= 500 or res.status_code == 429:
        raise AppleMusicRetryableError(f"{region} : Response status {res.status_code}")

    if res.status_code >= 400:
        raise AppleMusicFatalError(f"{region} : Response status {res.status_code}")

    try:
        data = res.json()
    except ValueError as e:
        raise AppleMusicFatalError(f"{region} : Response data is not json {e}") from e

    try:
        obj_feed = data["feed"]
    except KeyError as e:
        raise AppleMusicFatalError(
            f"{region} : attribute json is invalid : {list(data.keys())}"
        ) from e

    if not isinstance(obj_feed, dict) or "results" not in obj_feed:
        raise AppleMusicFatalError(f"{region} : Attribute data is not valid")

    if len(_as_list(obj_feed["results"])) == 0:
        raise AppleMusicRetryableError(f"{region} : feed result is empty")

    return data


def fetch_with_retry(region: str, limit: int) -> dict:
    for attempt in range(1, MAX_ATTEMPT + 1):
        try:
            return fetch(region, limit)
        except AppleMusicRetryableError as e:
            if attempt == MAX_ATTEMPT:
                raise AppleMusicFatalError(
                    f"Failed after {attempt} attempts : {e}"
                ) from e
            print(f"{region} : Retrying {attempt}x : {e}")
            delay = BASE_DELAY * (2**attempt) + random.uniform(0, 1)
            time.sleep(delay)


def main():
    regions = ["id", "us"]
    for region in regions:
        print(fetch_with_retry(region, 100))


if __name__ == "__main__":
    main()
