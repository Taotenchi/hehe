# Ẩn Biểu Tượng Taskbar (Giữ Alt + Tab) — Windows 11

Chương trình Python (chỉ dùng thư viện chuẩn `tkinter` + `ctypes`, không cần cài thêm package) cho phép bạn chọn bất kỳ cửa sổ ứng dụng nào đang mở và nhấn phím tắt toàn cục để **ẩn biểu tượng ứng dụng khỏi Taskbar** trong khi:

- Ứng dụng **vẫn hoạt động bình thường** (Wi-Fi, tải dữ liệu, phát nhạc, tiến trình nền hoàn toàn không bị ảnh hưởng).
- **Ứng dụng vẫn xuất hiện trong `Alt + Tab` tích hợp**: Khi có ít nhất một ứng dụng đang ẩn Taskbar, nhấn `Alt + Tab` (hoặc `Alt + Shift + Tab`) sẽ hiện bộ chuyển cửa sổ tích hợp bao gồm cả các ứng dụng đang ẩn Taskbar; thả `Alt` để chuyển thẳng sang cửa sổ đó mà biểu tượng vẫn tiếp tục ẩn khỏi Taskbar.
- Nhấn lại phím tắt một lần nữa để **hiện lại biểu tượng trên Taskbar**.
- **Không hiện icon lông vũ Python trên Taskbar** (tự ẩn biểu tượng của chính công cụ khỏi Taskbar, có thể ẩn hẳn cửa sổ vào nền và gọi lại bằng phím tắt `Ctrl + Alt + M`).

## Cách chạy

- Chạy không hiện cửa sổ Terminal / CMD (khuyên dùng): nhấn đúp vào `launch_silent.bat` hoặc chạy:
  ```powershell
  pythonw main.py
  ```
- Hoặc chạy từ Terminal:
  ```powershell
  python main.py
  ```

## Phím tắt mặc định

- **`Ctrl + Alt + H`**: Ẩn / Hiện biểu tượng của **cửa sổ đã chọn** khỏi Taskbar.
- **`Ctrl + Alt + Shift + H`**: Ẩn / Hiện biểu tượng của **cửa sổ đang active (đang mở trước mặt)** khỏi Taskbar.
- **`Ctrl + Alt + M`**: Ẩn / Hiện **cửa sổ công cụ này** (ẩn vào nền mà không cần icon trên Taskbar hay System Tray).

## Kiểm thử

```powershell
python -m unittest -v test_taskbar_hider.py
```
