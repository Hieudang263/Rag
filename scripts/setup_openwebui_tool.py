"""
OpenWebUI Custom Tool: Upload Tri Thức HoiBanTron
==================================================
Script mã nguồn Tool định dạng Python cho OpenWebUI.
Đăng ký Tool này trong Workspace -> Tools trên OpenWebUI (http://localhost:3000)
để người dùng có thể gửi file trực tiếp trong chat window vào data/inbox của hệ thống.

LƯU Ý: Đây là đường TUỲ CHỌN (gọi API thủ công). Đường CHÍNH đã được nối sẵn:
docker-compose bind thư mục uploads của OpenWebUI vào ``data/inbox/openwebui``, nên
mọi file user kéo-thả vào khung chat đã tự động chảy vào pipeline mà không cần Tool
này. Xem docs/OPENWEBUI_AND_RAG_MONITORING_GUIDE.md §3.2.
"""

TOOL_CODE = '''import requests

class Tools:
    def __init__(self):
        pass

    def upload_to_hoibantron(self, file_path: str, filename: str) -> str:
        """
        Upload một file tài liệu trực tiếp vào kho tri thức Hội Bàn Tròn (data/inbox)
        để băm BM25 và nạp vào Qdrant.

        :param file_path: Đường dẫn file cục bộ cần upload.
        :param filename: Tên file (ví dụ: hopdong.pdf).
        """
        try:
            # /ingest/upload nhận multipart với field "files" (list[UploadFile]).
            # Gửi raw body + ?filename= sẽ bị FastAPI từ chối với HTTP 422.
            with open(file_path, "rb") as f:
                res = requests.post(
                    "http://fpt-api:8000/ingest/upload",
                    files={"files": (filename, f)},
                    params={"auto_run": "true"},
                    timeout=120,
                )
            if res.status_code == 200:
                data = res.json()
                return data.get("message", f"Đã nhận {filename} vào Hội Bàn Tròn.")
            return f"Upload thất bại với mã lỗi HTTP {res.status_code}: {res.text}"
        except Exception as e:
            return f"Lỗi khi upload file: {e}"
'''

if __name__ == "__main__":
    print("=== Custom Tool cho OpenWebUI ===")
    print(TOOL_CODE)
