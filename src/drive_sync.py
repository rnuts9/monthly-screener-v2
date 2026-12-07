"""
Self-contained Google Drive sync module for reading symbol lists/caches
and uploading final backtest HTML + monthly screener outputs.
"""
import io
import json
import os
import pandas as pd
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload
from src.config import DRIVE_FOLDER_ID, GOOGLE_CREDENTIALS_JSON


def get_drive_service():
    if not GOOGLE_CREDENTIALS_JSON:
        return None
    info = json.loads(GOOGLE_CREDENTIALS_JSON)
    creds = service_account.Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/drive"]
    )
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def download_csv_if_exists(filename: str) -> pd.DataFrame | None:
    service = get_drive_service()
    if not service:
        return None
    query = f"name = '{filename}' and '{DRIVE_FOLDER_ID}' in parents and trashed = false"
    res = service.files().list(q=query, fields="files(id, name)").execute()
    files = res.get("files", [])
    if not files:
        return None
    file_id = files[0]["id"]
    request = service.files().get_media(fileId=file_id)
    fh = io.BytesIO()
    downloader = MediaIoBaseDownload(fh, request)
    done = False
    while not done:
        _, done = downloader.next_chunk()
    fh.seek(0)
    return pd.read_csv(fh)


def upload_or_update_file(local_path: str, mime_type: str = "text/html") -> str | None:
    service = get_drive_service()
    if not service or not os.path.exists(local_path):
        return None
    filename = os.path.basename(local_path)
    query = f"name = '{filename}' and '{DRIVE_FOLDER_ID}' in parents and trashed = false"
    res = service.files().list(q=query, fields="files(id, name)").execute()
    files = res.get("files", [])
    media = MediaFileUpload(local_path, mimetype=mime_type, resumable=True)
    if files:
        file_id = files[0]["id"]
        updated = service.files().update(fileId=file_id, media_body=media).execute()
        return updated.get("id")
    meta = {"name": filename, "parents": [DRIVE_FOLDER_ID]}
    created = service.files().create(body=meta, media_body=media, fields="id").execute()
    return created.get("id")
