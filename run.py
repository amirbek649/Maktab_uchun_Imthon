import socket
import uvicorn


def get_local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


if __name__ == "__main__":
    local_ip = get_local_ip()
    print("=" * 60)
    print("BSB Elektron baholash platformasi ishga tushmoqda...")
    print("Brauzerda ochish uchun (shu kompyuterda): http://127.0.0.1:8000")
    print("                                   yoki: http://localhost:8000")
    if local_ip != "127.0.0.1":
        print(f"Boshqa kompyuter/telefonlardan (Wi-Fi): http://{local_ip}:8000")
    print("ESLATMA: 0.0.0.0:8000 manzilini emas, yuqoridagi manzillarni oching!")
    print("=" * 60)
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=False)
