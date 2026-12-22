# Ẩn Biểu Tượng Taskbar — Windows 11

Chương trình Python (chỉ dùng thư viện chuẩn `tkinter` + `ctypes`, không cần cài thêm package) cho phép bạn chọn bất kỳ cửa sổ ứng dụng nào đang mở và nhấn phím tắt để **ẩn biểu tượng ứng dụng khỏi Taskbar** trong khi ứng dụng vẫn hoạt động bình thường (Wi-Fi, tải dữ liệu, phát nhạc, tiến trình nền không bị ảnh hưởng).

## Hành vi chuyển cửa sổ

- **`Alt + Tab` (gốc của Windows)**: Chỉ hiển thị các ứng dụng đang hiện (ứng dụng đã ẩn không xuất hiện trong Taskbar lẫn `Alt + Tab`).
- **`Alt + 1`**: Nhảy thẳng sang cửa sổ đang ẩn; nhấn **`Alt + 1`** lần nữa để quay lại ngay ứng dụng trước đó.

## Cách chạy

- Chạy không hiện cửa sổ Terminal / CMD (khuyên dùng): nhấn đúp vào `launch_silent.bat` hoặc chạy:
  ```powershell
  pythonw main.py
  ```
- Hoặc chạy từ Terminal:
  ```powershell
  python main.py
  ```

## Phím tắt mặc định (có thể đổi trong app)

- **`Ctrl + Alt + H`**: Ẩn / Hiện biểu tượng của **cửa sổ đã chọn** khỏi Taskbar.
- **`Ctrl + Alt + Shift + H`**: Ẩn / Hiện biểu tượng của **cửa sổ đang active**.
- **`Alt + 1`**: Chuyển thẳng qua **cửa sổ đang ẩn**, bấm **`Alt + 1`** lần nữa để quay về ứng dụng trước đó.
- **`Ctrl + Alt + M`**: Ẩn / Hiện **cửa sổ công cụ này** (ẩn vào nền mà không hiện icon trên Taskbar hay System Tray).

## Kiểm thử

```powershell
python -m unittest -v test_taskbar_hider.py
```
