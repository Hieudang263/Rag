"""
OpenWebUI Custom Tool: Upload Tri Thức HoiBanTron
==================================================
Script mã nguồn Tool định dạng Python cho OpenWebUI.
Đăng ký Tool này trong Workspace -> Tools trên OpenWebUI (http://localhost:3000)
để người dùng có thể gửi file trực tiếp trong chat window vào data/inbox của hệ thống.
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
            with open(file_path, "rb") as f:
                res = requests.post(
                    f"http://fpt-api:8000/ingest/upload?filename={filename}",
                    data=f.read(),
                )
            if res.status_code == 200:
                return res.json().get("message", "Upload thành công vào Hội Bàn Tròn!")
            return f"Upload thất bại với mã lỗi HTTP {res.status_code}: {res.text}"
        except Exception as e:
            return f"Lỗi khi upload file: {e}"
'''

if __name__ == "__main__":
    print("=== Custom Tool cho OpenWebUI ===")
    print(TOOL_CODE)
