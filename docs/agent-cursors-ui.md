# Phương án UI nhất quán + Agent Cursors cho mọi T3Lab MCP

> Cùng một file trong 5 repo: `t3lab_mcp-revit`, `t3lab_mcp-cad`, `t3lab_mcp-sketchup`, `t3lab_mcp-archicad`, `t3lab_mcp-tekla`.
> Sửa ở một repo thì chép sang 4 repo còn lại trong cùng đợt. Chuẩn gốc: Agent Cursors của **t3lab-revit-api**
> (`T3Lab.extension/lib/core/agent_cursors.py`, `agent_cursors_overlay.py`, commit "HUD: list every file, scroll back
> through earlier steps", 2026-12-02).

## 1. Mục tiêu

1. Mỗi app (Revit, AutoCAD, SketchUp, Archicad, Tekla Structures) có MCP riêng nhưng **nhìn và nói giống nhau**: cùng bảng màu, cùng chữ,
   cùng thứ tự trên thanh Agent Cursors, cùng mã lỗi.
2. Người dùng **cuộn lại được toàn bộ action** của AI (không chỉ 3–6 bước cuối) và thấy **mọi file AI đang làm**, kể cả
   file mở trên nền (không có cửa sổ), file export / import / publish.
3. Một cửa sổ chung — **T3Lab Agent Bar** — xem được tất cả app cùng lúc, kể cả Archicad và Tekla (không có thanh trong app).
4. Một version cho mọi MCP: **1.1.0** (2026-12-07: các repo MCP gộp lịch sử về một bản 1.0.0; 2026-12-12: 1.1.0, tier mặc định `trusted`; t3lab-revit-api giữ version riêng).

## 2. Năm MCP

| | Revit MCP | CAD MCP | SketchUp MCP | Archicad MCP | Tekla MCP |
|---|---|---|---|---|---|
| Server name | `t3lab-revit-mcp` | `t3lab-cad-mcp` | `t3lab-sketchup-mcp` | `t3lab-archicad-mcp` | `t3lab-tekla-mcp` |
| Trong app | Add-in C# (Loader + Core) | Add-in C# (bundle) | Extension Ruby | — (JSON API có sẵn của Archicad + Tapir) | Agent `T3LabTekla.exe` cạnh Tekla (Open API, ngoài process) |
| Cổng | 48910–48918 | 48900–48908 | 48920–48928 | 19723–19743 (của Archicad) | 48930–48938 |
| Dữ liệu | `%APPDATA%\T3LabRevit` | `%APPDATA%\T3LabCAD` | `%APPDATA%\T3LabSketchUp` | `%APPDATA%\T3LabArchicad` | `%APPDATA%\T3LabTekla` |
| Biến môi trường | `T3LABREVIT_*` | `T3LABCAD_*` | `T3LABSKETCHUP_*` | `T3LABARCHICAD_*` | `T3LABTEKLA_*` |
| Thanh Agent Cursors | HUD WPF nổi | Palette AutoCAD | HtmlDialog | T3Lab Agent Bar | T3Lab Agent Bar |
| Hàng đợi nhiều AI | `Conductor.cs` | `Conductor.cs` | `conductor.rb` (cùng luật) | khoá file `slot.lock` | `Conductor.cs` (trong agent) |
| Show on model | con trỏ + khung trên view | transient graphics | Overlay (SketchUp 2023+) | `highlight_elements` (Tapir) | `select_objects` |
| Mã "bận" | `revit_busy` | `autocad_busy` | `sketchup_busy` | `archicad_busy` | `tekla_busy` |

t3lab-revit-api (pyRevit, server `t3lab-revit`, cổng 48884–48894, `%APPDATA%\T3LabAI`) là chuẩn tham chiếu và chạy song song.

## 3. Thứ dùng chung (đổi cùng nhau)

| Thứ | File | Ghi chú |
|---|---|---|
| Bảng màu sáng / tối, màu action, màu agent, chữ | `T3Style.cs` (Revit, CAD — giống hệt nhau trừ namespace), `t3style.rb` + `ui/agent_bar.html` (SketchUp), `PAPER/NIGHT/ACTIONS` trong `t3lab_agent_bar.py`, `PAPER/NIGHT` trong `t3lab_mcp_settings.py` | T3 Lattice của T3Lab Harness (`design/design-system/tokens.css`): sáng = Paper, tối = Night; nút chính mực đen / trắng, focus cyan. Action: create xanh lá, modify xanh dương, delete đỏ, view tím, file cyan, code vàng, read xám. Agent theo vai trò như harness: app AI bên ngoài cam `#D2681A` (data-5), T3Lab Harness cyan, không tên xám; agent thứ hai cùng lúc lấy màu dự phòng (xanh dương, tím, hồng, xanh lá, vàng), hai agent không bao giờ cùng màu (`T3Style.Distinct`). Cam thương hiệu `#EA680C` chỉ còn ở chấm tín hiệu của logo / tiêu đề thanh |
| Số dòng | `FeedSize 30 · FeedShown 6 · FilesMax 30 · FilesShown 5 · AgentRows 3` | Agent Bar: `HISTORY_MAX 500`, `FILES_MAX 60`, `FEED_SHOWN 8` (cửa sổ tổng) |
| Khung bridge | `bridge/t3lab_<host>_bridge.py` | `--agent --tier --deny --lane --queue-wait --audit` (mặc định lấy từ `settings.json` của MCP Settings, cờ / biến thắng); CLI `status tools help call cursors bar connect settings verify` (+ `reload` ở Revit / CAD) |
| Khối activity | đoạn `# activity (T3Lab Agent Bar)` trong mỗi bridge | Giống hệt nhau; chỉ khác hằng `HOST` |
| T3Lab Agent Bar | `bridge/t3lab_agent_bar.py` | Giống hệt nhau ở 5 repo |
| MCP Settings | `bridge/t3lab_mcp_settings.py`, `tests/test_settings.py` | Giống hệt nhau ở 5 repo. Bản gọn MCP Control của T3Lab Lite: tab Connect (Connect all / Check / Remove / Copy config) + Settings (tier, deny, queue wait, audit, pause ở Archicad / Tekla, autostart ở Revit / AutoCAD). Mở từ ribbon **Settings** (Revit, AutoCAD `T3MCPSETTINGS`), menu Extensions › T3Lab MCP › MCP Settings (SketchUp), nút **Settings** của Agent Bar, `bridge.py settings`. Không có tool MCP: chỉ người dùng |
| Mã lỗi | `{error_code, message, retryable, nothing_ran, hint}` | `<host>_busy`, `paused_by_user`, `tier_denied`, `tool_denied`, `<host>_not_running`, `timeout`, `bridge_error` (+ `tapir_missing` ở Archicad) |
| Icon | T3 Space Line (32 grid, nét 2, một chi tiết cam `#EA680C` = tín hiệu logo) | `T3Icons.cs` (Revit, CAD), `icons/*.svg` (SketchUp) |
| Theme | `theme` trong `settings.json` (`auto` / `night` / `paper`, mặc định `auto`) | `auto` theo theme của app: add-in ghi `dark` / `light` vào `<data folder>\host_theme` khi app chạy và xoá khi app đóng (Revit 2024+ qua UIThemeManager, Revit cũ = light; AutoCAD qua `COLORTHEME`, theo dõi khi đổi; SketchUp Windows = light). Không có app nào nói (Archicad, Tekla, SketchUp Mac, app chưa mở) → Night. MCP Settings và Agent Bar đọc cùng file; nút Dark / Light của Agent Bar ghi đè đến khi đóng thanh |

## 4. Thanh Agent Cursors trong app — bố cục chuẩn

Từ trên xuống (cùng thứ tự, cùng chữ ở Revit HUD, AutoCAD palette, SketchUp dialog):

1. **Header**: chấm cam · `T3Lab Agent Cursors` · `2 agents · Working` (Paused / Working / Waiting / Thinking / Idle).
2. **Card mỗi agent** (tối đa 3): con trỏ màu agent, tên, trạng thái (`In line · 1 ahead`, `Waiting for Revit`, `Working`,
   `Thinking`, `Idle`), `16 calls · 21 changes`, goal, thanh tiến độ + tasks (`✓` xong, `▸` đang làm, `○` chưa), băng
   "đang chạy" tô màu action.
3. Ghi chú Paused (khi pause).
4. **RECENT** — `24 steps · scroll for more` bên phải. Mỗi dòng: vạch màu action · `✓ ✕ ⏸ –` · caption · chip agent ·
   thời gian; dòng hai = `3 changed · 1.2 s` hoặc lỗi.
5. **FILES** — `12 files · scroll for more`. Mỗi dòng: tên file (đậm = file đang active) · nhãn `background` · `3 calls · 12 s`
   · chấm màu từng agent đã đụng file.
6. Show on model / drawing · Follow.
7. Pause / Resume · Select changes (n) · Replay · Clear. Footer `© Copyright by T3Lab` (SketchUp, Agent Bar).

### Cuộn lịch sử (yêu cầu 2026-12-02)

- RECENT giữ **30** bước (`FeedSize`), hiện **6** dòng (`FeedShown`), còn lại **cuộn** — thanh không cao thêm.
- FILES giữ **30** file (`FilesMax`), hiện **5** dòng (`FilesShown`), còn lại cuộn.
- **Giữ vị trí cuộn**: khi người dùng đã cuộn lùi và có bước mới chèn lên đầu, offset tăng đúng chiều cao các dòng mới
  để các dòng đang xem đứng yên (Revit: `ScrollViewer.ScrollToVerticalOffset`, CAD: `AutoScrollPosition`, SketchUp / Agent
  Bar: `scrollTop`). Bước được nhận diện bằng `agent | caption | thời điểm`.
- Palette AutoCAD là canvas tự vẽ, docked: cả palette cuộn (RECENT + FILES vẽ đủ), không lồng scroller.
- Clear xoá RECENT, FILES, goals và danh sách đã sửa.

### "File" và "background" theo app

| App | FILES gồm | `background` khi |
|---|---|---|
| Revit | model mỗi call chạy trong (`revit_document`) | model mở không cửa sổ (`manage_document background=true`) |
| AutoCAD | bản vẽ mỗi call chạy trong (`autocad_document`) | bản vẽ mở trên nền (`open_document background=true`) |
| SketchUp | model đang mở + file export / import / component / texture mà call dùng | không phải model trong cửa sổ |
| Archicad (Agent Bar) | file / thư mục trong tham số (publish, path...) | luôn (Archicad chỉ có một project mở) |
| Tekla (Agent Bar) | file trong tham số (report...) | luôn (Tekla chỉ có một model mở) |

## 5. T3Lab Agent Bar — một cửa sổ cho mọi MCP

`python -I %APPDATA%\T3Lab<Host>\bridge.py bar` (bridge nào cũng mở được cùng một cửa sổ).

**Nguồn**: mỗi bridge ghi `%APPDATA%\T3Lab<Host>\activity.jsonl`, hai dòng mỗi call:

```json
{"ts": 1764680000.12, "host": "SketchUp", "phase": "start", "call": "4312-7", "session": "4312", "agent": "claude-ai",
 "tool": "export_model", "title": "Export model", "kind": "file", "file": "house.dae", "path": "C:/out/house.dae", "background": true}
{"ts": 1764680001.40, "host": "SketchUp", "phase": "end", "call": "4312-7", ..., "ok": true, "error_code": null, "s": 1.28}
```

- **Không bao giờ ghi giá trị tham số** (dữ liệu bản vẽ, text của người dùng) — chỉ tên tool, tên / đường dẫn file, thời gian.
- `kind` = màu action (`read create modify delete file view code`), suy từ tên tool + `readOnlyHint`.
- Quá 512 KB → đổi tên thành `activity.1.jsonl`, ghi file mới. `--audit=0` tắt cả audit lẫn activity.
- Archicad và Tekla ghi thêm dòng `phase: "narrate"` (goal / tasks) vì không có thanh trong app.

**Cửa sổ** (tkinter, stdlib): header `N agents · Working`; tab lọc **All · Revit · AutoCAD · SketchUp · Archicad · Tekla**; **NOW**
(call đang chạy, giây đang đếm); **RECENT** (500 bước, 8 dòng hiện, cuộn, giữ vị trí); **FILES** (60 file, 5 dòng hiện,
cuộn; vạch màu theo app, nhãn `background`, chấm agent; double-click mở thư mục); theme theo MCP Settings (mục Theme ở §3), nút Dark / Light ghi đè, Clear (chỉ ẩn, không xoá
log), **Pause / Resume Archicad** và **Pause / Resume Tekla** (file `%APPDATA%\T3LabArchicad\paused`, `%APPDATA%\T3LabTekla\paused`; `NO_BAR`). Call có start mà 15 phút chưa end hiện `?` (lost).

## 6. Lộ trình

| Giai đoạn | Nội dung | Trạng thái |
|---|---|---|
| P1 | SketchUp MCP + Archicad MCP mới; Revit / CAD: RECENT cuộn 30 bước + FILES; activity log + Agent Bar ở 4 bridge; version 3.0.0 (nay 1.0.0) | **Xong** — cần kiểm chứng trong từng app (mục 7) |
| P2 | t3lab-revit-api (pyRevit) ghi `%APPDATA%\T3LabAI\activity.jsonl` cùng schema → Agent Bar thấy cả T3Lab pyRevit; thêm `("Revit (T3Lab)", "T3LabAI")` vào `HOSTS` | Đề xuất |
| P3 | Agent Bar hiện goal / tasks của mọi app (Revit / CAD / SketchUp ghi dòng `narrate` như Archicad) | Đề xuất |
| P4 | MCP Control (t3lab-revit-api, T3LabLite) cài / kết nối `T3LabSketchUp.zip`, `T3LabArchicad.zip`, `T3LabTekla.zip` như `T3LabCAD.zip` | Xong (2026-12-07) — cần kiểm chứng trong Revit |
| P4b | Tekla MCP (agent Open API 2023–2026) + T3Lab Harness catalogue `t3lab-tekla`; mọi MCP về **1.0.0** | Xong (2026-12-07) — cần kiểm chứng trong Tekla |
| P5 | Archicad: palette trong app (add-on C++ nhỏ hoặc Tapir) + con trỏ trên view; Pause ngay trong Archicad | Đề xuất |
| P6 | Một Conductor xuyên app (khoá máy) khi nhiều app cùng mở và tài nguyên máy hạn chế | Cân nhắc |

## 7. Kiểm chứng (NEEDS VERIFICATION trong app thật)

CI chỉ chạy được bridge với mock / API giả lập; C# đã compile cho mọi version (Revit 2022–2027, AutoCAD R24–R26).

- [ ] Revit: HUD — RECENT cuộn bằng con lăn khi HUD không active (WS_EX_NOACTIVATE), giữ vị trí khi có bước mới; FILES hiện model mở nền với nhãn `background`; 100 % và 150 % DPI.
- [ ] AutoCAD: palette — cuộn cả palette, giữ vị trí; FILES với `open_document background=true`; theme sáng / tối.
- [ ] SketchUp 2021 / 2024 / 2026: extension nạp, server lên cổng 48920, toolbar + bar; `create_box`, `export_model`; Undo một bước; Overlay (2023+).
- [ ] Archicad 26 / 27 / 28 + Tapir: `get_status`, `query_elements`, `move_elements`, `publish_set`; tên lệnh Tapir khớp bản đang cài.
- [ ] Tekla Structures 2023 / 2024 / 2025 / 2026: bridge tự chạy agent đúng version, `get_status`, `query_objects`, `create_beam`, `create_bolts`, `move_objects`, Undo, `create_report`; Pause Tekla trên Agent Bar.
- [ ] Agent Bar trên Windows: mở bằng `bridge.py bar`, tab lọc, cuộn, double-click mở thư mục, Pause Archicad / Tekla.
