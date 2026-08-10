import httpx


class HttpClientManager:
    _client: httpx.AsyncClient | None = None

    @classmethod
    def get_client(cls) -> httpx.AsyncClient:
        """
        Khởi tạo hoặc trả về instance httpx.AsyncClient duy nhất (Singleton).
        Sử dụng Limits để tránh lỗi cạn kiệt cổng (port exhaustion) trên WSL.
        """
        if cls._client is None:
            limits = httpx.Limits(max_connections=100, max_keepalive_connections=20)
            cls._client = httpx.AsyncClient(limits=limits)
        return cls._client

    @classmethod
    async def close(cls):
        """
        Đóng httpx client an toàn, giải phóng các kết nối ngầm.
        """
        if cls._client is not None:
            await cls._client.aclose()
            cls._client = None
