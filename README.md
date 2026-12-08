# T3Lab Tekla MCP — Tekla Structures cho Claude và các AI app

Cùng họ với [T3Lab Revit MCP](https://github.com/thanhtranarch/t3lab_mcp-revit),
[T3Lab CAD MCP](https://github.com/thanhtranarch/t3lab_mcp-cad), [T3Lab SketchUp MCP](https://github.com/thanhtranarch/t3lab_mcp-sketchup)
và [T3Lab Archicad MCP](https://github.com/thanhtranarch/t3lab_mcp-archicad): cho phép Claude Desktop / Claude Code / ChatGPT /
Cursor / Copilot / T3Lab Harness làm việc với **model đang mở trong Tekla Structures 2023–2026** qua Model Context Protocol.

- **Đọc:** `get_status`, `query_objects` (part, beam, column, plate, assembly, bolt, weld, grid, component; lọc name / profile /
  material / class / phase), `get_selection`, `get_object_info`, `get_report_properties` (WEIGHT, LENGTH, ASSEMBLY_POS...),
  `list_phases`, `list_drawings`.
- **Dựng hình:** `create_beam` (beam, column, panel, footing), `create_column`, `create_plate`, `create_grid`, `create_bolts`, `create_weld`.
- **Sửa / xoá:** `modify_parts`, `set_user_properties` (UDA), `set_phase`, `move_objects`, `copy_objects`, `delete_objects`, `select_objects`.
- **File:** `save_model`, `create_report` (report template ra file).
- **Macro:** `run_macro` (chỉ tier `experimental`, client có người ngồi xem).
- **Bridge:** `list_tekla_instances`, `switch_tekla_instance`, `t3lab_narrate`, `agent_cursors` (Pause trên T3Lab Agent Bar).

Đơn vị: **mm, độ**. Object gọi bằng **id** của Tekla. Mỗi tool sửa model kết thúc bằng một `CommitChanges` (một bước Undo).

**Xem trước rồi mới áp dụng** (`modify_parts` trừ start / end, `set_user_properties`, `set_phase`, `delete_objects`): gọi với
`dry_run: true` để nhận danh sách thay đổi (tính từ giá trị hiện tại, không chạy trong Tekla: `preview_fidelity: "computed"`)
và `preview_token`; gọi lại đúng tool, đúng tham số kèm `preview_token` để áp dụng đúng như vậy, một lần, kèm kiểm tra lại
(`verify`). Object bị đổi sau khi xem trước → `stale_preview`. Agent cần token (`%APPDATA%\T3LabTekla\auth_token`, wire protocol 1);
bridge không bao giờ gửi `dry_run` cho agent cũ không hỗ trợ. Chi tiết: [docs/review-before-apply.md](docs/review-before-apply.md).

## Cài đặt

Cách dễ nhất: **T3Lab MCP Control → Connect → Tekla Structures** (T3Lab / T3Lab Lite trong Revit), hoặc T3Lab Harness.

Hoặc bằng PowerShell (tải release mới nhất, chép vào `%APPDATA%\T3LabTekla`, đăng ký server `t3lab-tekla-mcp` cho các AI app):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
```

Không cần chép gì vào thư mục của Tekla, không cần khởi động lại Tekla. Mở một model trong Tekla Structures; khi AI gọi tool
đầu tiên, bridge tự chạy agent đúng version (`%APPDATA%\T3LabTekla\agent\<2023|2024|2025|2026>\T3LabTekla.exe`).
Agent tự thoát khi Tekla đóng.

Kiểm tra: `python -I %APPDATA%\T3LabTekla\bridge.py status` (exit 0 = Tekla trả lời).

**Chưa kiểm chứng trong Tekla Structures thật** — CI build agent cho cả 4 version và chạy bridge với agent giả lập
(`tests/mock_tekla.py`). Agent gửi kèm các DLL Tekla Open API từ NuGet (Trimble); kiểm tra điều khoản Tekla Open API trước khi phát hành rộng.

## Kiến trúc

| Phần | File | Ghi chú |
|---|---|---|
| Agent | `src/T3LabTekla.Agent/` | `T3LabTekla.exe`, .NET Framework 4.8. Tekla Open API chạy ngoài process: agent là một process nhỏ cạnh Tekla, nối qua `new Model()`. TCP 127.0.0.1:**48930–48938**, một JSON mỗi dòng (cùng giao thức Revit / CAD / SketchUp MCP). Một mutex mỗi version Tekla. |
| Hàng đợi công bằng | `Conductor.cs` | Cùng file với Revit / CAD MCP: lane person trước task / auto, round robin theo agent, quá `queue_wait_s` → `tekla_busy` (`nothing_ran`). |
| Tools | `Tools.cs`, `Tk.cs`, `Registry.cs` | Thêm tool: `Registry.Add(...)` rồi `python -I scripts/gen_tools_snapshot.py`. |
| Bridge MCP stdio | `bridge/t3lab_tekla_bridge.py` | Cùng khung bridge: `--tier`, `--deny`, `--agent`, `--lane`, `--queue-wait`, `--audit`, CLI (`status`, `tools`, `help`, `call`, `cursors`, `bar`, `connect`, `verify`). Tự chạy agent khi chưa có agent nào trả lời. |
| Agent Bar chung | `bridge/t3lab_agent_bar.py` | Cùng file trong 5 repo T3Lab MCP. Tekla không có thanh trong app: **Pause / Resume Tekla** nằm trên Agent Bar (`%APPDATA%\T3LabTekla\paused`). |

Build một version: `dotnet build src/T3LabTekla.Agent -c Release -p:TeklaVersion=2025` (2023, 2024, 2025, 2026).

## MCP Settings

Một cửa sổ nhỏ, bản gọn của MCP Control trong T3Lab Lite, giống hệt nhau ở 5 T3Lab MCP (`bridge/t3lab_mcp_settings.py`).
Mở bằng T3Lab Agent Bar (`bridge.py bar`) (nút **Settings**), hoặc `python -I "%APPDATA%\T3LabTekla\bridge.py" settings`.

| Tab | Việc |
|---|---|
| **Connect** | *Connect all AI apps* · *Check* · *Remove* (chạy `bridge.py connect`, kết quả hiện ngay trong cửa sổ) · đoạn JSON `mcpServers` + *Copy* cho AI app khác |
| **Settings** | AI được làm gì: *Read only* / *Change* / *Everything* (= `--tier` read · trusted · experimental) · tool bị chặn (`--deny`) · thời gian chờ lượt tối đa (`--queue-wait`) · audit log · Pause AI trong Tekla (file `paused`) |

Lưu ở `%APPDATA%\T3LabTekla\settings.json`, áp cho **mọi** AI app dùng Tekla từ lệnh gọi kế tiếp (không cần restart AI app).
Cờ `--tier` / `--deny` hoặc biến `T3LABTEKLA_*` trong config của một AI app vẫn thắng cho app đó. Không có tool MCP nào đổi
được cài đặt này: chỉ người dùng (cửa sổ hoặc `bridge.py settings set tier=read deny=a,b queue_wait_s=60 audit=off`).
Python nhúng (embeddable) không có tkinter: khi đó cửa sổ mở `settings.json` trong Notepad.

## Chạy cùng các T3Lab MCP khác

Server `t3lab-tekla-mcp`, cổng 48930–48938, `%APPDATA%\T3LabTekla`, biến môi trường `T3LABTEKLA_*`.
(CAD MCP: 48900–48908, Revit MCP: 48910–48918, SketchUp MCP: 48920–48928, Archicad MCP: cổng JSON API 19723–19743 của Archicad.)

## Kiểm thử

```bash
dotnet run --project tests/conductor_test
dotnet run --project tests/preview_test
python -I scripts/gen_tools_snapshot.py --check
python -I tests/smoke_bridge.py
python -I tests/test_register.py
python -I tests/test_settings.py
```

## Lịch sử

| Version | Nội dung |
|---|---|
| 1.0.0 | Bản đầu: agent Tekla Open API (Tekla Structures 2023–2026) 23 tool, bridge stdio, hàng đợi công bằng, Pause trên T3Lab Agent Bar. Mọi T3Lab MCP cùng version 1.0.0. |
