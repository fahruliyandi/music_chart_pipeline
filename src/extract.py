import requests
import time
import random
import json
from datetime import datetime, timezone, timedelta
import logging
import boto3
from dotenv import load_dotenv

logger = logging.getLogger(__name__)

load_dotenv()
s3 = boto3.client("s3")

TIMEOUT_SECOND = 60
DELAY_REQ_SECONDS = 1.0
BASE_URL = "https://rss.marketingtools.apple.com/api/v2/"
MAX_ATTEMPT = 3
BASE_DELAY = 2
MAX_LIMIT = 100
REGIONS = ["id", "us"]
WIB = timezone(timedelta(hours=7))
S3_BUCKET = "fahrul-music-chart-raw"


class AppleMusicRetryableError(Exception):
    pass


class AppleMusicFatalError(Exception):
    pass


class AppleMusicExtractFailedError(Exception):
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

    if region not in REGIONS:
        raise AppleMusicFatalError(f"region {region} is not in {REGIONS} ")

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
        raise AppleMusicRetryableError(f"{region} : feed results is empty")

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
            logger.warning("%s : Retrying %dx : %s", region, attempt, e)
            delay = BASE_DELAY * (2**attempt) + random.uniform(0, 1)
            time.sleep(delay)


def fetch_clean(region: str, limit: int) -> dict:
    data = fetch_with_retry(region, limit)
    obj_feed = data["feed"]
    results = obj_feed["results"]

    for result in results:
        result.pop("artworkUrl100", "")

    return data


def _write_to_s3(bucket: str, key: str, data: dict) -> None:
    s3.put_object(
        Bucket=bucket,
        Key=key,
        Body=json.dumps(data, ensure_ascii=False).encode("utf-8"),
        ContentType="application/json",
    )


def _delete_from_s3(bucket: str, key: str) -> None:
    s3.delete_object(
        Bucket=bucket,
        Key=key,
    )


def extract_region(region: str, limit: int, run_date: str) -> None:
    prefix = f"raw/scope={region}/dt={run_date}/"
    success_marker = prefix + "_SUCCESS"

    data = fetch_clean(region, limit)
    file = prefix + "chart.json"
    obj_feed = data["feed"]
    total_result = len(_as_list(obj_feed["results"]))
    feed_updated = obj_feed.get("updated", "")

    if total_result != limit:
        raise AppleMusicFatalError(
            f"Invalid result region {region} : request {limit}, get {total_result}"
        )

    _delete_from_s3(S3_BUCKET, success_marker)

    _write_to_s3(S3_BUCKET, file, data)

    now = datetime.now(WIB).strftime("%Y-%m-%d %H:%M:%S %Z")

    status = {
        "region": region,
        "fetched_at": now,
        "run_date": run_date,
        "limit": limit,
        "total_songs": total_result,
        "feed_updated": feed_updated,
    }

    _write_to_s3(S3_BUCKET, success_marker, status)

    logger.info("Extract region %s success for date %s at %s", region, run_date, now)


def main():
    gagal = []
    run_date = datetime.now(WIB).strftime("%Y-%m-%d")
    limit_proses = 100

    for region in REGIONS:
        try:
            extract_region(region, limit_proses, run_date)
        except AppleMusicFatalError as e:
            gagal.append(region)
            logger.error("region %s error : %s", region, e)

    logger.info("Selesai. Gagal: %s", gagal or "tidak ada")

    if gagal:
        return 1

    return 0


def lambda_handler(event, context):

    logger.setLevel(logging.INFO)
    result = main()
    if result == 1:
        raise AppleMusicExtractFailedError("Extraction failed. Please check log")


if __name__ == "__main__":

    handler = logging.StreamHandler()
    handler.setFormatter(
        logging.Formatter("%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")
    )
    logger.addHandler(handler)
    lambda_handler({}, None)
