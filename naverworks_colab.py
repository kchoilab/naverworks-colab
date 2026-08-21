"""
NAVER WORKS Drive helper for Google Colab.

Shared-drive structure:
users/
├── student 1/
├── student 2/
└── ...

Each student works inside users/<student_folder>/ and may also use their own
NAVER WORKS My Drive.
"""

from __future__ import annotations

import secrets
import time
import urllib.parse
from datetime import datetime, timezone
from getpass import getpass
from pathlib import Path
from typing import Optional

import requests


AUTH_URL = "https://auth.worksmobile.com/oauth2/v2.0/authorize"
TOKEN_URL = "https://auth.worksmobile.com/oauth2/v2.0/token"
API_BASE = "https://www.worksapis.com/v1.0"


class NaverWorksDrive:
    def __init__(
        self,
        client_id: str,
        client_secret: str,
        student_folder: str,
        redirect_uri: str = "https://kchoilab.com/naverworks-auth/",
        shared_drive_name: str = "users",
    ):
        if not client_id:
            raise ValueError("client_id is required.")
        if not client_secret:
            raise ValueError("client_secret is required.")
        if not student_folder or not student_folder.strip():
            raise ValueError("student_folder is required.")

        self.client_id = client_id
        self.client_secret = client_secret
        self.student_folder = student_folder.strip().strip("/")
        self.redirect_uri = redirect_uri
        self.shared_drive_name = shared_drive_name

        self.access_token: Optional[str] = None
        self.refresh_token: Optional[str] = None
        self.access_token_expires_at: Optional[float] = None
        self.session: Optional[requests.Session] = None
        self.shared_drive_id: Optional[str] = None

    def login(self) -> None:
        oauth_state = secrets.token_urlsafe(24)

        params = {
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "scope": "file",
            "response_type": "code",
            "state": oauth_state,
        }

        login_url = AUTH_URL + "?" + urllib.parse.urlencode(params)

        print("아래 URL을 새 브라우저 탭에서 여세요:\n")
        print(login_url)
        print("\nNAVER WORKS 로그인 후 브라우저 주소창의 전체 URL을 복사하세요.")

        redirected_url = getpass(
            "\n로그인 완료 후 주소창의 전체 URL을 붙여 넣으세요: "
        ).strip()

        parsed = urllib.parse.urlparse(redirected_url)
        query = urllib.parse.parse_qs(parsed.query)

        returned_state = query.get("state", [None])[0]
        authorization_code = query.get("code", [None])[0]

        if returned_state != oauth_state:
            raise RuntimeError(
                "OAuth state 값이 일치하지 않습니다. 다시 로그인하세요."
            )

        if not authorization_code:
            raise RuntimeError(
                "Authorization Code를 찾지 못했습니다. "
                "로그인 완료 후 주소창의 전체 URL을 복사했는지 확인하세요."
            )

        r = requests.post(
            TOKEN_URL,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={
                "code": authorization_code,
                "grant_type": "authorization_code",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "redirect_uri": self.redirect_uri,
            },
        )

        if not r.ok:
            print("Token 발급 실패")
            print("HTTP status:", r.status_code)
            print(r.text)
            r.raise_for_status()

        token_data = r.json()
        self._store_token_response(token_data, initial_login=True)

        self.session = requests.Session()
        self._update_session_authorization()

        print("NAVER WORKS 로그인 성공")

    def connect(self) -> None:
        self._require_login()
        self._ensure_access_token()

        r = self._check(
            self.session.get(
                f"{API_BASE}/sharedrives",
                params={"count": 100},
            )
        )

        shared_drives = r.json().get("sharedrives", [])

        matches = [
            d for d in shared_drives
            if d.get("name") == self.shared_drive_name
        ]

        if not matches:
            raise RuntimeError(
                f"공동 드라이브 '{self.shared_drive_name}'를 찾지 못했습니다."
            )

        if len(matches) > 1:
            raise RuntimeError(
                f"이름이 '{self.shared_drive_name}'인 공동 드라이브가 여러 개 있습니다."
            )

        self.shared_drive_id = matches[0]["sharedriveId"]

        root_items = self._list_children("shared", None)

        student_match = next(
            (
                item for item in root_items
                if item.get("fileType") == "FOLDER"
                and item.get("fileName") == self.student_folder
            ),
            None,
        )

        if student_match is None:
            visible = [
                item.get("fileName")
                for item in root_items
                if item.get("fileType") == "FOLDER"
            ]
            raise RuntimeError(
                f"{self.shared_drive_name}/{self.student_folder}/ "
                f"폴더를 찾지 못했습니다.\n"
                f"현재 확인 가능한 폴더: {visible}"
            )

        self._check(
            self.session.get(
                f"{API_BASE}/users/me/drive/files",
                params={"count": 20},
            )
        )

        print("Drive 연결 성공")
        print(
            f"공동 드라이브: "
            f"{self.shared_drive_name}/{self.student_folder}/"
        )
        print("내 드라이브: 사용 가능")

    # ---------- Student shared folder ----------

    def download_student(
        self,
        remote_folder: str,
        remote_name: str,
        local_dir: str = "/content",
        local_name: Optional[str] = None,
    ) -> str:
        return self._download_one(
            "shared",
            self._student_path(remote_folder),
            remote_name,
            local_dir,
            local_name,
        )

    def upload_student(
        self,
        local_path: str,
        remote_folder: str = "/",
        remote_name: Optional[str] = None,
        overwrite: bool = True,
    ):
        return self._upload_one(
            "shared",
            local_path,
            self._student_path(remote_folder),
            remote_name,
            overwrite,
        )

    def download_student_folder(
        self,
        remote_folder: str,
        local_parent: str = "/content",
        local_name: Optional[str] = None,
    ) -> str:
        return self._download_folder(
            "shared",
            self._student_path(remote_folder),
            local_parent,
            local_name,
        )

    def upload_student_folder(
        self,
        local_folder: str,
        remote_parent: str = "/",
        remote_name: Optional[str] = None,
        overwrite: bool = True,
    ) -> str:
        return self._upload_folder(
            "shared",
            local_folder,
            self._student_path(remote_parent),
            remote_name,
            overwrite,
        )

    # ---------- Private My Drive ----------

    def download_private(
        self,
        remote_folder: str,
        remote_name: str,
        local_dir: str = "/content",
        local_name: Optional[str] = None,
    ) -> str:
        return self._download_one(
            "private",
            remote_folder,
            remote_name,
            local_dir,
            local_name,
        )

    def upload_private(
        self,
        local_path: str,
        remote_folder: str = "/",
        remote_name: Optional[str] = None,
        overwrite: bool = True,
    ):
        return self._upload_one(
            "private",
            local_path,
            remote_folder,
            remote_name,
            overwrite,
        )

    def download_private_folder(
        self,
        remote_folder: str,
        local_parent: str = "/content",
        local_name: Optional[str] = None,
    ) -> str:
        return self._download_folder(
            "private",
            remote_folder,
            local_parent,
            local_name,
        )

    def upload_private_folder(
        self,
        local_folder: str,
        remote_parent: str = "/",
        remote_name: Optional[str] = None,
        overwrite: bool = True,
    ) -> str:
        return self._upload_folder(
            "private",
            local_folder,
            remote_parent,
            remote_name,
            overwrite,
        )

    # ---------- Internal helpers ----------

    def _store_token_response(
        self,
        token_data: dict,
        initial_login: bool = False,
    ) -> None:
        """Store Access/Refresh Tokens and calculate Access Token expiry."""
        self.access_token = token_data["access_token"]

        new_refresh_token = token_data.get("refresh_token")
        if new_refresh_token:
            self.refresh_token = new_refresh_token
        elif initial_login and not self.refresh_token:
            raise RuntimeError(
                "NAVER WORKS가 Refresh Token을 반환하지 않았습니다."
            )

        expires_in = int(token_data.get("expires_in", 3600))
        self.access_token_expires_at = time.time() + expires_in

    def _update_session_authorization(self) -> None:
        if self.session is not None and self.access_token:
            self.session.headers.update({
                "Authorization": f"Bearer {self.access_token}"
            })

    def _access_token_needs_refresh(self) -> bool:
        if not self.access_token:
            return True

        if self.access_token_expires_at is None:
            return True

        # Refresh one minute early to avoid expiring during an API request.
        return time.time() >= (self.access_token_expires_at - 60)

    def refresh_access_token(self) -> None:
        """Refresh the Access Token without asking the user to log in again."""
        if not self.refresh_token:
            raise RuntimeError(
                "Refresh Token이 없습니다. login()을 다시 실행하세요."
            )

        r = requests.post(
            TOKEN_URL,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            data={
                "refresh_token": self.refresh_token,
                "grant_type": "refresh_token",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
            },
        )

        if not r.ok:
            print("Access Token 갱신 실패")
            print("HTTP status:", r.status_code)
            print(r.text)
            r.raise_for_status()

        # If Refresh Token Rotation is ON, NAVER WORKS returns a new
        # refresh_token. _store_token_response() replaces the previous one.
        # If Rotation is OFF, no new refresh_token is returned, so the
        # existing refresh_token is retained.
        self._store_token_response(r.json())
        self._update_session_authorization()

        print("Access Token 자동 갱신 완료")

    def _ensure_access_token(self) -> None:
        self._require_login()

        if self._access_token_needs_refresh():
            self.refresh_access_token()

    def _require_login(self) -> None:
        if self.session is None or self.access_token is None:
            raise RuntimeError("먼저 login()을 실행하세요.")

    def _check(self, response: requests.Response) -> requests.Response:
        if not response.ok:
            print("HTTP status:", response.status_code)
            print(response.text)
        response.raise_for_status()
        return response

    @staticmethod
    def _normalize_parts(path: str):
        if path is None or path in ("", "/"):
            return []
        return [p for p in str(path).strip("/").split("/") if p]

    def _student_path(self, path: str = "/") -> str:
        path = str(path or "/").strip("/")
        if not path:
            return f"/{self.student_folder}"
        return f"/{self.student_folder}/{path}"

    def _drive_root_url(self, drive: str) -> str:
        self._require_login()
        self._ensure_access_token()

        if drive == "shared":
            if not self.shared_drive_id:
                raise RuntimeError("먼저 connect()를 실행하세요.")
            sid = urllib.parse.quote(self.shared_drive_id, safe="")
            return f"{API_BASE}/sharedrives/{sid}/files"

        if drive == "private":
            return f"{API_BASE}/users/me/drive/files"

        raise ValueError("drive must be 'shared' or 'private'.")

    def _children_url(self, drive: str, folder_id: Optional[str]) -> str:
        root = self._drive_root_url(drive)
        if folder_id is None:
            return root
        fid = urllib.parse.quote(folder_id, safe="")
        return f"{root}/{fid}/children"

    def _create_folder_url(self, drive: str, parent_id: Optional[str]) -> str:
        root = self._drive_root_url(drive)
        if parent_id is None:
            return f"{root}/createfolder"
        pid = urllib.parse.quote(parent_id, safe="")
        return f"{root}/{pid}/createfolder"

    def _upload_request_url(self, drive: str, parent_id: Optional[str]) -> str:
        root = self._drive_root_url(drive)
        if parent_id is None:
            return root
        pid = urllib.parse.quote(parent_id, safe="")
        return f"{root}/{pid}"

    def _download_request_url(self, drive: str, file_id: str) -> str:
        root = self._drive_root_url(drive)
        fid = urllib.parse.quote(file_id, safe="")
        return f"{root}/{fid}/download"

    def _list_children(self, drive: str, folder_id: Optional[str] = None):
        url = self._children_url(drive, folder_id)
        items = []
        cursor = None

        while True:
            params = {"count": 200}
            if cursor:
                params["cursor"] = cursor

            r = self._check(
                self.session.get(url, params=params)
            )
            data = r.json()
            items.extend(data.get("files", []))

            cursor = (
                data.get("responseMetaData", {})
                .get("nextCursor")
            )

            if not cursor:
                break

        return items

    def _find_child(
        self,
        drive: str,
        parent_id: Optional[str],
        name: str,
        want_folder: Optional[bool] = None,
    ):
        for item in self._list_children(drive, parent_id):
            if item.get("fileName") != name:
                continue

            is_folder = item.get("fileType") == "FOLDER"

            if want_folder is None or want_folder == is_folder:
                return item

        return None

    def _create_folder(
        self,
        drive: str,
        parent_id: Optional[str],
        name: str,
    ):
        r = self._check(
            self.session.post(
                self._create_folder_url(drive, parent_id),
                json={"fileName": name},
            )
        )
        return r.json()

    def _resolve_folder(
        self,
        drive: str,
        path: str,
        create: bool = False,
    ) -> Optional[str]:
        parts = self._normalize_parts(path)
        parent_id = None

        for part in parts:
            item = self._find_child(
                drive,
                parent_id,
                part,
                want_folder=True,
            )

            if item is None:
                if not create:
                    raise FileNotFoundError(
                        f"원격 폴더를 찾지 못했습니다: {path}"
                    )

                item = self._create_folder(
                    drive,
                    parent_id,
                    part,
                )

            parent_id = item["fileId"]

        return parent_id

    def _find_file(
        self,
        drive: str,
        remote_folder: str,
        remote_name: str,
    ):
        folder_id = self._resolve_folder(drive, remote_folder)

        item = self._find_child(
            drive,
            folder_id,
            remote_name,
            want_folder=False,
        )

        if item is None:
            raise FileNotFoundError(
                f"원격 파일을 찾지 못했습니다: "
                f"{remote_folder.rstrip('/')}/{remote_name}"
            )

        return item

    def _find_folder_item(self, drive: str, remote_folder: str):
        parts = self._normalize_parts(remote_folder)

        if not parts:
            return {"fileName": "/", "fileId": None, "fileType": "FOLDER"}

        parent_path = "/" + "/".join(parts[:-1])
        parent_id = self._resolve_folder(drive, parent_path)

        item = self._find_child(
            drive,
            parent_id,
            parts[-1],
            want_folder=True,
        )

        if item is None:
            raise FileNotFoundError(
                f"원격 폴더를 찾지 못했습니다: {remote_folder}"
            )

        return item

    def _download_file_id(self, drive: str, file_id: str, local_path) -> str:
        r = self.session.get(
            self._download_request_url(drive, file_id),
            allow_redirects=False,
        )
        self._check(r)

        download_url = r.headers.get("Location")

        if not download_url:
            raise RuntimeError(
                "NAVER WORKS에서 다운로드 URL을 반환하지 않았습니다."
            )

        local_path = Path(local_path)
        local_path.parent.mkdir(parents=True, exist_ok=True)

        self._ensure_access_token()

        with requests.get(
            download_url,
            headers={"Authorization": f"Bearer {self.access_token}"},
            stream=True,
        ) as dl:
            dl.raise_for_status()

            with open(local_path, "wb") as f:
                for chunk in dl.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        f.write(chunk)

        return str(local_path)

    def _upload_file_to_parent(
        self,
        drive: str,
        local_path,
        parent_id: Optional[str],
        remote_name: str,
        overwrite: bool = True,
    ):
        local_path = Path(local_path)

        if not local_path.is_file():
            raise FileNotFoundError(
                f"Colab 파일을 찾지 못했습니다: {local_path}"
            )

        stat = local_path.stat()
        modified = datetime.fromtimestamp(
            stat.st_mtime,
            tz=timezone.utc,
        ).isoformat()

        payload = {
            "fileName": remote_name,
            "fileSize": stat.st_size,
            "modifiedTime": modified,
            "overwrite": overwrite,
        }

        r = self._check(
            self.session.post(
                self._upload_request_url(drive, parent_id),
                json=payload,
            )
        )

        upload_url = r.json()["uploadUrl"]

        self._ensure_access_token()

        with open(local_path, "rb") as f:
            upload = requests.post(
                upload_url,
                headers={"Authorization": f"Bearer {self.access_token}"},
                files={
                    "Filedata": (
                        remote_name,
                        f,
                        "application/octet-stream",
                    )
                },
            )

        upload.raise_for_status()

        try:
            return upload.json()
        except Exception:
            return {
                "status": upload.status_code,
                "fileName": remote_name,
            }

    def _download_one(
        self,
        drive: str,
        remote_folder: str,
        remote_name: str,
        local_dir: str = "/content",
        local_name: Optional[str] = None,
    ) -> str:
        item = self._find_file(drive, remote_folder, remote_name)

        if local_name is None:
            local_name = remote_name

        output = Path(local_dir) / local_name

        self._download_file_id(
            drive,
            item["fileId"],
            output,
        )

        print(f"다운로드 완료: {output}")
        return str(output)

    def _upload_one(
        self,
        drive: str,
        local_path,
        remote_folder: str = "/",
        remote_name: Optional[str] = None,
        overwrite: bool = True,
    ):
        local_path = Path(local_path)

        if remote_name is None:
            remote_name = local_path.name

        folder_id = self._resolve_folder(
            drive,
            remote_folder,
            create=True,
        )

        result = self._upload_file_to_parent(
            drive,
            local_path,
            folder_id,
            remote_name,
            overwrite,
        )

        print("업로드 완료")
        return result

    def _download_folder_recursive(
        self,
        drive: str,
        remote_folder_id: Optional[str],
        local_folder,
    ):
        local_folder = Path(local_folder)
        local_folder.mkdir(parents=True, exist_ok=True)

        for item in self._list_children(drive, remote_folder_id):
            target = local_folder / item["fileName"]

            if item["fileType"] == "FOLDER":
                self._download_folder_recursive(
                    drive,
                    item["fileId"],
                    target,
                )
            else:
                print(f"[다운로드] {target}")
                self._download_file_id(
                    drive,
                    item["fileId"],
                    target,
                )

    def _download_folder(
        self,
        drive: str,
        remote_folder: str,
        local_parent: str = "/content",
        local_name: Optional[str] = None,
    ) -> str:
        folder = self._find_folder_item(drive, remote_folder)

        if remote_folder in ("", "/"):
            default_name = (
                self.shared_drive_name
                if drive == "shared"
                else "my_drive"
            )
        else:
            default_name = folder["fileName"]

        if local_name is None:
            local_name = default_name

        destination = Path(local_parent) / local_name

        self._download_folder_recursive(
            drive,
            folder["fileId"],
            destination,
        )

        print(f"폴더 다운로드 완료: {destination}")
        return str(destination)

    def _get_or_create_child_folder(
        self,
        drive: str,
        parent_id: Optional[str],
        name: str,
    ) -> str:
        item = self._find_child(
            drive,
            parent_id,
            name,
            want_folder=True,
        )

        if item is not None:
            return item["fileId"]

        return self._create_folder(
            drive,
            parent_id,
            name,
        )["fileId"]

    def _upload_folder_recursive(
        self,
        drive: str,
        local_folder,
        remote_parent_id: Optional[str],
        overwrite: bool = True,
    ):
        local_folder = Path(local_folder)

        for item in sorted(local_folder.iterdir()):
            if item.is_dir():
                child_id = self._get_or_create_child_folder(
                    drive,
                    remote_parent_id,
                    item.name,
                )

                self._upload_folder_recursive(
                    drive,
                    item,
                    child_id,
                    overwrite,
                )

            elif item.is_file():
                print(f"[업로드] {item}")

                self._upload_file_to_parent(
                    drive,
                    item,
                    remote_parent_id,
                    item.name,
                    overwrite,
                )

    def _upload_folder(
        self,
        drive: str,
        local_folder,
        remote_parent: str = "/",
        remote_name: Optional[str] = None,
        overwrite: bool = True,
    ) -> str:
        local_folder = Path(local_folder)

        if not local_folder.is_dir():
            raise NotADirectoryError(
                f"Colab 폴더를 찾지 못했습니다: {local_folder}"
            )

        if remote_name is None:
            remote_name = local_folder.name

        remote_parent_id = self._resolve_folder(
            drive,
            remote_parent,
            create=True,
        )

        destination_id = self._get_or_create_child_folder(
            drive,
            remote_parent_id,
            remote_name,
        )

        self._upload_folder_recursive(
            drive,
            local_folder,
            destination_id,
            overwrite,
        )

        remote_path = f"{remote_parent.rstrip('/')}/{remote_name}/"
        print(f"폴더 업로드 완료: {remote_path}")
        return remote_path
