# AI Orchestrator MVP

Bản thử nghiệm chạy trên Windows với Python 3.12+ và Git. Codex CLI và Google Antigravity CLI dùng tài khoản đăng nhập qua công cụ chính thức của từng hãng. Demo chạy độc lập với tài khoản AI.

## Dashboard Orchestrator Studio

Giải nén đủ các file rồi mở PowerShell trong thư mục `ai-orchestrator-mvp`.

```powershell
python .\dashboard.py
```

Dashboard mở tại [http://127.0.0.1:8765](http://127.0.0.1:8765). Nếu cổng đang được dùng, thêm `--port 8766`.

### Canvas trực tiếp, model và VS Code

- Kéo node để sắp xếp, kéo vùng trống để di chuyển khung nhìn và dùng nút thu phóng. Bấm node để xem thông tin vai trò, model và các tin nhắn liên quan. Trong chế độ thủ công, node tương ứng với từng nhiệm vụ và đường nối thể hiện điều kiện phụ thuộc.
- Dashboard nhận sự kiện bằng Server-Sent Events. Khi nhận `team_message`, JavaScript gọi `WorkflowCanvas.lightConnection(sender, recipient)`. CSS điều khiển hiệu ứng sáng và chuyển động của dấu tin nhắn dọc đường nối. Mở lại lịch sử vẫn thấy quan hệ và nội dung nhưng không phát lại hiệu ứng cho các tin cũ.
- Mục **Đội Agent** cấu hình model mặc định. Trong chế độ tự điều phối, bật **Ghim Agent và model cho nhóm file** nếu muốn cố định người thực hiện và model của các file đó. Harness từ chối việc gộp file đã ghim vào các Agent hoặc model khác nhau vào cùng một nhiệm vụ.
- Chọn một nhiệm vụ đã bắt đầu, mở **Kết quả** rồi bấm **Mở worktree trong VS Code**. Nút **VS Code** cạnh nhật ký mở bản tích hợp. Dashboard gọi ứng dụng VS Code trên chính máy đang chạy server và mở đúng thư mục Git của lượt chạy. Không cần cài extension.
- Để chạy với AI thật bằng Ollama, mở Ollama và kiểm tra model chat đã tải. Trong **Đội Agent**, chọn nhà cung cấp **Ollama cục bộ** rồi chọn model, hoặc dùng **Dùng Ollama cho toàn đội**. Trong **Thiết lập**, chọn **Tài khoản thật**, nhập repo Git, nhánh đích và lệnh kiểm thử. Thêm nhóm file trước khi chạy. Với máy có ít VRAM hoặc model nạp chậm trên GPU, có thể chạy Dashboard bằng `$env:ORCHESTRATOR_OLLAMA_CPU='1'; python .\dashboard.py` để sử dụng CPU.

Chế độ tài khoản thật sử dụng CLI Codex, Antigravity hoặc API chat cục bộ của Ollama theo từng Agent. Model Ollama phải xuất hiện trong danh sách model chat đang được Ollama phục vụ. Có thể dùng nhiều Agent riêng biệt cùng một model để làm và review.

### Tài khoản, token và quota

1. Trong **Tài khoản Agent**, tạo hồ sơ Codex rồi chọn **Tạo liên kết đăng nhập**. Mở liên kết ChatGPT được trả về và xác thực với tài khoản cần gán. Chọn **Kiểm tra** để xem trạng thái và các cửa sổ quota Codex hiện có.
2. Trong **Đội Agent**, chọn tài khoản và model cho từng Agent. Qua **Đội nghiệp vụ**, có thể gán Agent đó cho bất kỳ vai trò nào. Việc riêng vẫn có thể ghim một Agent và model ở nhóm file. Các hồ sơ Codex dùng thư mục `CODEX_HOME` riêng dưới `runs/accounts`. Codex quản lý và lưu phiên xác thực tại đó. Không đưa các thư mục phiên vào Git.
3. Bảng **Token và quota** cộng token đầu vào, đầu ra và tổng theo Agent trong lượt đang xem. Codex lấy số liệu từ `turn.completed`; Ollama lấy từ API chat; Antigravity lấy từ JSON headless khi CLI hỗ trợ. Dấu `—` biểu thị thiếu số liệu. Demo không phát sinh token AI. Quota Codex thuộc tài khoản, nên hai Agent cùng hồ sơ sẽ có chung một quota. Ollama chạy cục bộ. Dashboard giữ Antigravity ở phiên CLI mặc định và không suy ra quota nếu CLI chưa trả số liệu.

### Nhập plugin MCP từ GitHub

Trong **Công cụ MCP** chọn **Nhập plugin MCP từ GitHub** rồi nhập repo, nhánh và đường dẫn manifest nếu cần. Mặc định Dashboard đọc `.mcp.json`, `mcp.json` hoặc `.vscode/mcp.json`. Chức năng nhận các server stdio trong `mcpServers` hoặc `servers`. Sau khi xem lệnh, chọn server, điền tên tool được công bố và `Arguments JSON`. Chỉ bật gửi file khi tool thực sự nhận `files` và cần dữ liệu đó.

Bước xem trước chỉ tải repo và đọc JSON. Sau khi anh xác nhận đăng ký, công cụ mới xuất hiện trong các danh sách MCP của vai trò hoặc nhiệm vụ. Tool chạy khi được gán và sử dụng trong một lượt. Cần chuẩn bị runtime và thông tin xác thực của plugin theo tài liệu repo. Kết nối Streamable HTTP hoặc plugin không cung cấp cấu hình MCP stdio cần adapter riêng.

### Đội nghiệp vụ tự điều phối

1. Mở **Đội nghiệp vụ**, chọn Agent và công cụ cho mười vai trò. Chỉnh model của từng Agent trong **Đội Agent**. Mobile có thể tham gia tư vấn trước khi bật tùy chọn giao code Mobile.
2. Đặt yêu cầu sản phẩm tại **Thiết lập** và khai báo các file được phép sửa. Các nhóm file trên bản nháp là phạm vi và gợi ý. Quản lý dự án quyết định việc thực tế, người phụ trách và phụ thuộc sau khi đọc đề xuất từ các vai trò.
3. Bấm **Demo đội nghiệp vụ** hoặc **Chạy đội nghiệp vụ**. Mục **Trao đổi giữa các Agent** hiển thị tin nhắn gửi theo vai trò. Mỗi lượt xử lý nhận hộp thư riêng và các hồ sơ cần cho nghiệp vụ, gồm brief CEO, lộ trình Product, đặc tả BA, bản bàn giao UI/UX và kế hoạch QA. Product dùng dữ liệu tham chiếu hoặc công cụ MCP được gán và phải ghi rõ giả định khi chưa có dữ liệu thị trường.
4. Khi QA yêu cầu sửa một nhiệm vụ, Harness bàn giao phát hiện về đúng Agent và cho một lần sửa lại trên cùng worktree. Bản thử lại chỉ đi vào nhánh tích hợp khi QA duyệt diff mới. Hai bản ứng viên được giữ ở các nhánh `ai/review-*` trong bản sao để đối chiếu.
5. Sau khi các lệnh kiểm thử đạt, QA đánh giá bản tích hợp, DevOps ghi nhận khả năng phát hành và rollback, rồi CEO quyết định nghiệm thu. Nếu bật duyệt thủ công, người dùng còn phải bấm **Duyệt merge**. Luồng cập nhật nhánh đích trong bản sao của lượt chạy. Bước DevOps tạo báo cáo, không triển khai sang hạ tầng thật.

Các lượt thảo luận và phản hồi AI trong demo được mô phỏng. Hộp thư, việc chuyển hồ sơ, worktree, commit, review gate, MCP và lệnh kiểm thử chạy trên Harness thật. Chế độ tài khoản CLI dùng đúng nhà cung cấp và model đã gán cho từng Agent. Có thể tắt **Tự trao đổi và phân việc** để lập nhiệm vụ thủ công như trước.

- **Đội Agent** quản lý Agent đầu não, nhà cung cấp và model mặc định. Mỗi nhiệm vụ có thể chọn model khác nếu tài khoản CLI hỗ trợ.
- **Nhiệm vụ nghề nghiệp** gồm Frontend, Backend, Kiểm thử, Tài liệu kỹ thuật và Bàn giao. Mỗi mẫu đề xuất Agent, công cụ và cách bắt đầu. Chọn lại theo nội dung việc, sau đó khai báo từng file được sửa và các nhiệm vụ cần làm trước.
- **Nhập repo GitHub** nhận `owner/repo` hoặc URL HTTPS của GitHub, tùy chọn một nhánh. Bản tải về nằm ở `runs/repositories/`. Dashboard tự điền đường dẫn và nhánh. Repo riêng dùng thông tin đăng nhập Git đã cấu hình trên Windows. Khai báo phạm vi file và lệnh kiểm thử trong thiết lập trước khi chạy tài khoản thật.
- **Kết quả** hiển thị tên worktree, commit, đầu ra công cụ, phản hồi review và diff. Mặc định workflow dừng để anh duyệt merge. Nhánh đích được cập nhật trong bản sao thuộc lượt chạy. Để đưa kết quả về repo đã nhập, thực hiện bước `git fetch` và `git merge --ff-only` như hướng dẫn dưới đây.

### Harness và Model Context Protocol

Harness dùng schema nhiệm vụ chung và một adapter CLI cho từng nhà cung cấp. Ba công cụ đi kèm là UI Inventory, OpenAPI Contract và Markdown Outline. Chúng chạy qua một MCP server stdio. Harness thực hiện JSON-RPC `initialize`, `notifications/initialized`, `tools/list` và `tools/call`, rồi ghi kết quả vào thư mục lượt chạy và đưa vào ngữ cảnh của model. Việc gọi công cụ được xác định bởi cấu hình nhiệm vụ.

Để gắn thêm công cụ MCP, tạo `plugins/plugins.json` bằng cấu hình local. Mỗi mục gắn một tool của server stdio vào dropdown của dashboard. Ví dụ dùng server đi kèm để kiểm tra một tài liệu mẫu:

```json
[
  {
    "id": "docs-custom",
    "name": "Tài liệu qua MCP",
    "description": "Kiểm tra cấu trúc tài liệu tham chiếu.",
    "mcp": {
      "command": "python",
      "args": ["C:/path/to/ai-orchestrator-mvp/mcp_server.py"],
      "tool": "docs-outline",
      "arguments": {},
      "includeFiles": true
    }
  }
]
```

Khởi động lại dashboard sau khi sửa manifest. `includeFiles` mặc định tắt, chỉ bật nếu tool nhận tham số `files` và được phép đọc file trong phạm vi nhiệm vụ. Các lệnh MCP là chương trình mà anh tự cài và tin cậy. Bản này hỗ trợ MCP stdio, chưa triển khai Streamable HTTP hoặc OAuth trực tiếp cho server MCP từ xa. Codex và Antigravity vẫn xác thực riêng qua CLI của từng hãng.

## Chạy demo

Giải nén, mở PowerShell tại thư mục có `orchestrator.py`, rồi chạy:

```powershell
python .\orchestrator.py --demo
```

Demo tạo một kho Git mẫu, phân hai việc độc lập vào hai worktree, sau đó chạy việc thứ ba dựa trên kết quả đã được duyệt. Phản hồi của agent và reviewer trong demo được mô phỏng. Git worktree, commit, merge và kiểm tra nội dung đều chạy thật. Thư mục `runs\run-...` chứa bản sao kho Git, `plan.json`, `events.jsonl`, các báo cáo review và log kiểm tra.

## Kết nối tài khoản thật

1. Mở `codex login` và hoàn tất đăng nhập bằng tài khoản ChatGPT. Kiểm tra lại bằng `codex login status`.
2. Mở `agy` và đăng nhập Google bằng luồng chính thức. Thoát CLI sau khi đăng nhập.
3. Thử trên một repo cá nhân có sẵn nhánh `main`. Chọn một yêu cầu nhỏ và chỉ định từng file agent có thể sửa bằng `--file`. Dùng `--context` nếu cần gửi thêm file tham chiếu cho các agent.

Ví dụ PowerShell 7 trên một repo dùng Python có sẵn file kiểm thử `verify_notes.py`:

```powershell
python .\orchestrator.py `
  --repo 'C:\Projects\demo' `
  --goal 'Viết hai ghi chú độc lập về cách khởi động giao diện và cách chạy backend.' `
  --file 'docs/frontend.md' `
  --file 'docs/backend.md' `
  --context 'README.md' `
  --check-json '["python", "verify_notes.py"]'
```

Dùng `--planner agy` nếu muốn Google Antigravity làm đầu não. Hai CLI chia vai thực hiện và review chéo. Runner gửi mục tiêu, nội dung các file đã chọn và diff cho các nhà cung cấp liên quan. Chọn phạm vi tránh thông tin xác thực và chọn lệnh kiểm tra tin cậy phù hợp với repo. Lệnh kiểm tra chạy cục bộ trong bản sao.

Sau khi log báo `merged`, mở thư mục `repo` của lượt chạy để xem `git log --graph --oneline` và đối chiếu diff. Để lấy kết quả sang repo gốc, vào một checkout sạch của `main` rồi chạy:

```powershell
git fetch 'C:\path\to\runs\run-...\repo' main
git merge --ff-only FETCH_HEAD
```

Git sẽ từ chối fast-forward nếu lịch sử đã rẽ nhánh. Có thể tích hợp lại từ `main` mới khi xảy ra tình huống này.

## Cách điều phối

| Thành phần | Trách nhiệm |
|---|---|
| Agent đầu não | Chia mục tiêu thành các nhiệm vụ có thứ tự phụ thuộc, phạm vi file và tiêu chí hoàn thành. |
| Runner | Gán worker và reviewer, giới hạn tối đa hai việc mỗi đợt, tạo worktree cho từng nhiệm vụ, kiểm tra phạm vi và ghi nhật ký. |
| Worker | Đọc nội dung được giao và trả nội dung file đã sửa kèm tóm tắt. Runner áp dụng nội dung vào worktree của nhiệm vụ và tạo commit. |
| Reviewer | Kiểm tra diff của commit tích hợp thực tế. Provider thực hiện và provider review của mỗi nhiệm vụ khác nhau. |
| Nhánh tích hợp | Nhận từng commit một. Chỉ cập nhật `main` của bản sao sau khi toàn bộ review và kiểm tra đạt. |

Khi nhiệm vụ cần kết quả của việc khác, nó xuất phát từ commit tích hợp đã duyệt. Khi lỗi, runner lưu worktree và báo cáo của lượt chạy để xem lại. Các lỗi hạn mức hoặc đăng nhập nhận diện được được ghi trong sự kiện `blocked`. Phiên bản này giới hạn 1–8 nhiệm vụ, mỗi file có một chủ sở hữu trong một lượt. Ngữ cảnh giới hạn khoảng 16.000 ký tự, dành cho các chỉnh sửa file UTF-8 nhỏ. Việc áp dụng sửa đổi dựa trên nội dung file đầy đủ, chưa có xóa file. Repo thật và luồng Google đăng nhập cần được xác nhận trong lần chạy đầu tiên bằng tài khoản của anh.

## Mở rộng thành hệ thống dùng hằng ngày

1. **Skill + runner cục bộ.** Đưa quy tắc chia việc, định dạng bàn giao và tiêu chí review vào skill. Runner giữ hàng đợi và trạng thái trong SQLite, tạo worktree theo nhiệm vụ và chuyển đúng phần ngữ cảnh qua adapter CLI. Cho phép tiếp tục từ task bị gián đoạn và đổi worker khi tài khoản chạm hạn mức. Thêm quyền truy cập mã nguồn theo từng repo.
2. **Kiểm tra và tích hợp.** Chuyển ứng viên đã review vào pull request, chạy CI trên commit dự kiến merge và kiểm tra lại khi `main` thay đổi. PR chỉ được merge qua cơ chế bảo vệ nhánh của repo. Đặt lịch cho phần việc chạm chung schema, migration, lockfile hoặc hợp đồng API.
3. **Dashboard cục bộ.** Hiển thị agent đầu não, nhiệm vụ của từng worker, quan hệ phụ thuộc, worktree, thời gian chạy, kết quả review và hàng đợi merge. Hiển thị số liệu hạn mức khi CLI cung cấp; trường hợp thiếu số liệu dùng trạng thái khả dụng hoặc lỗi có thực. Đo tổng thời gian từ lúc giao đến khi merge, thời gian chờ review và số vòng sửa để so sánh một agent với nhiều agent.
4. **Adapter bổ sung.** Claude Code là lựa chọn cho người dùng có gói phù hợp với `claude -p`. Nếu phát hành công cụ cho người dùng khác, đối chiếu yêu cầu xác thực và phân phối của Anthropic. Có thể thêm Ollama chạy cục bộ cho các nhiệm vụ gọn như tóm tắt, phân loại và chuẩn bị bàn giao.

## Tài liệu

- [Đăng nhập Codex](https://developers.openai.com/codex/auth)
- [Codex non-interactive](https://developers.openai.com/codex/noninteractive)
- [Đăng nhập Google Antigravity CLI](https://antigravity.google/docs/cli/install/)
- [Antigravity CLI headless](https://antigravity.google/docs/cli/headless/)
- [Git worktree](https://git-scm.com/docs/git-worktree)
- [Claude Agent SDK với tài khoản Claude](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan)
- [Điều khoản Claude Code](https://code.claude.com/docs/en/legal-and-compliance)
