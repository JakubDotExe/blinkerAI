<#
.SYNOPSIS
    Ephemeral zero-install launcher for blinkerAI on Windows 10/11.
.DESCRIPTION
    Runs completely in memory with zero external dependencies and leaves no files on disk.
    Usage:
      irm https://raw.githubusercontent.com/JakubDotExe/blinkerAI/main/scripts/run.ps1 | iex
#>

$ErrorActionPreference = "Stop"

# Ensure TLS 1.2 is enabled on Windows PowerShell 5.1
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
} catch {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
}

$apiKey = $env:DEEPSEEK_API_KEY
if ([string]::IsNullOrWhiteSpace($apiKey)) {
    $sec = Read-Host "DeepSeek API key (hidden, RAM only)" -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
    try {
        $apiKey = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
    } finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    }
}

if ([string]::IsNullOrWhiteSpace($apiKey)) {
    Write-Error "blinkerAI: empty API key, aborting."
    return
}
$apiKey = $apiKey.Trim()

$model = if ([string]::IsNullOrWhiteSpace($env:BLINKERAI_MODEL)) { "deepseek-flash" } else { $env:BLINKERAI_MODEL }
$baseUrl = if ([string]::IsNullOrWhiteSpace($env:BLINKERAI_BASE_URL)) { "https://api.deepseek.com" } else { $env:BLINKERAI_BASE_URL.TrimEnd('/') }

$csharpCode = @'
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Imaging;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;

namespace BlinkerAI_v6
{
    internal static class Native
    {
        public const int WM_HOTKEY = 0x0312;
        public const uint MOD_ALT = 0x0001;
        public const uint MOD_CONTROL = 0x0002;
        public const uint MOD_SHIFT = 0x0004;
        public const uint MOD_NOREPEAT = 0x4000;

        public const int WS_EX_TRANSPARENT = 0x00000020;
        public const int WS_EX_TOOLWINDOW = 0x00000080;
        public const int WS_EX_LAYERED = 0x00080000;
        public const int WS_EX_NOACTIVATE = 0x08000000;

        public const uint WDA_MONITOR = 0x00000001;
        public const uint WDA_EXCLUDEFROMCAPTURE = 0x00000011;

        public static readonly IntPtr HWND_TOPMOST = new IntPtr(-1);
        public const uint SWP_NOSIZE = 0x0001;
        public const uint SWP_NOMOVE = 0x0002;
        public const uint SWP_NOACTIVATE = 0x0010;
        public const uint SWP_SHOWWINDOW = 0x0040;

        private const int STD_INPUT_HANDLE = -10;
        private const uint ENABLE_QUICK_EDIT_MODE = 0x0040;
        private const uint ENABLE_EXTENDED_FLAGS = 0x0080;

        [DllImport("user32.dll", SetLastError = true)]
        public static extern bool RegisterHotKey(IntPtr hWnd, int id, uint fsModifiers, uint vk);

        [DllImport("user32.dll", SetLastError = true)]
        public static extern bool UnregisterHotKey(IntPtr hWnd, int id);

        [DllImport("user32.dll")]
        public static extern short GetAsyncKeyState(int vKey);

        [DllImport("user32.dll", SetLastError = true)]
        public static extern bool SetWindowDisplayAffinity(IntPtr hWnd, uint dwAffinity);

        [DllImport("user32.dll", SetLastError = true)]
        public static extern bool SetWindowPos(IntPtr hWnd, IntPtr hWndInsertAfter, int x, int y, int cx, int cy, uint uFlags);

        [DllImport("user32.dll")]
        public static extern bool SetProcessDPIAware();

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern IntPtr GetStdHandle(int nStdHandle);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool GetConsoleMode(IntPtr hConsoleHandle, out uint lpMode);

        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool SetConsoleMode(IntPtr hConsoleHandle, uint dwMode);

        public static void DisableConsoleQuickEdit()
        {
            try
            {
                IntPtr h = GetStdHandle(STD_INPUT_HANDLE);
                uint mode;
                if (h != IntPtr.Zero && GetConsoleMode(h, out mode))
                {
                    mode &= ~ENABLE_QUICK_EDIT_MODE;
                    mode |= ENABLE_EXTENDED_FLAGS;
                    SetConsoleMode(h, mode);
                }
            }
            catch { }
        }

        public static void BringToTopMost(IntPtr hwnd)
        {
            if (hwnd == IntPtr.Zero) return;
            SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW);
        }

        public static void ExcludeFromCapture(IntPtr hwnd)
        {
            if (hwnd == IntPtr.Zero) return;
            if (!SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE))
            {
                SetWindowDisplayAffinity(hwnd, WDA_MONITOR);
            }
        }
    }

    internal enum IndicatorMode
    {
        Hidden,
        FlashArmed,
        FlashDisarmed,
        Loading,
        AnswerLabels,
        AnswerText,
        Error
    }

    internal sealed class QuizAnswer
    {
        public string Kind = "";
        public List<string> Answers = new List<string>();
        public string Text = "";
    }

    internal sealed class BlinkerState
    {
        public bool Armed = false;
        public IndicatorMode Mode = IndicatorMode.Hidden;
        public List<string> Answers = new List<string>();
        public string TextAnswer = "";
        public bool PopupOpen = false;
        public int RequestId = 0;
        public string LastKind = "";
        public List<string> LastAnswers = new List<string>();
        public string LastText = "";

        public void ToggleArmed()
        {
            RequestId++;
            Answers.Clear();
            TextAnswer = "";
            PopupOpen = false;
            LastKind = "";
            LastAnswers.Clear();
            LastText = "";
            Armed = !Armed;
            Mode = Armed ? IndicatorMode.FlashArmed : IndicatorMode.FlashDisarmed;
        }

        public int? StartCapture()
        {
            if (!Armed) return null;
            RequestId++;
            Answers.Clear();
            TextAnswer = "";
            PopupOpen = false;
            Mode = IndicatorMode.Loading;
            return RequestId;
        }

        public bool ApplyAnswer(int reqId, QuizAnswer ans)
        {
            if (!Armed || reqId != RequestId) return false;
            PopupOpen = false;
            LastKind = ans.Kind;
            LastAnswers = new List<string>(ans.Answers);
            LastText = ans.Text;

            if (ans.Kind == "text")
            {
                Answers.Clear();
                TextAnswer = ans.Text;
                Mode = IndicatorMode.AnswerText;
            }
            else
            {
                Answers = new List<string>(ans.Answers);
                TextAnswer = ans.Text;
                Mode = IndicatorMode.AnswerLabels;
            }
            return true;
        }

        public bool ApplyError(int reqId)
        {
            if (!Armed || reqId != RequestId) return false;
            Answers.Clear();
            TextAnswer = "";
            PopupOpen = false;
            Mode = IndicatorMode.Error;
            return true;
        }

        public bool TogglePopup()
        {
            if (!Armed || Mode == IndicatorMode.Loading || string.IsNullOrEmpty(LastKind))
                return false;

            if (!string.IsNullOrEmpty(LastText))
            {
                if (Mode == IndicatorMode.Hidden)
                {
                    Mode = (LastKind == "text") ? IndicatorMode.AnswerText : IndicatorMode.AnswerLabels;
                    Answers = new List<string>(LastAnswers);
                    TextAnswer = LastText;
                    PopupOpen = true;
                }
                else
                {
                    PopupOpen = !PopupOpen;
                }
                return true;
            }

            if (Mode == IndicatorMode.AnswerLabels)
            {
                Mode = IndicatorMode.Hidden;
                Answers.Clear();
                return true;
            }

            Mode = IndicatorMode.AnswerLabels;
            Answers = new List<string>(LastAnswers);
            TextAnswer = "";
            PopupOpen = false;
            return true;
        }

        public void ClearIndicator()
        {
            if (PopupOpen) return;
            Mode = IndicatorMode.Hidden;
            Answers.Clear();
            TextAnswer = "";
        }
    }

    internal static class MiniJson
    {
        public static string Escape(string s)
        {
            if (s == null) return "";
            var sb = new StringBuilder(s.Length + 16);
            foreach (char c in s)
            {
                switch (c)
                {
                    case '"': sb.Append("\\\""); break;
                    case '\\': sb.Append("\\\\"); break;
                    case '\b': sb.Append("\\b"); break;
                    case '\f': sb.Append("\\f"); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\t': sb.Append("\\t"); break;
                    default:
                        if (c < 0x20) sb.AppendFormat("\\u{0:x4}", (int)c);
                        else sb.Append(c);
                        break;
                }
            }
            return sb.ToString();
        }

        public static object Parse(string json)
        {
            int idx = 0;
            return ParseValue(json, ref idx);
        }

        private static void SkipWs(string s, ref int i)
        {
            while (i < s.Length && char.IsWhiteSpace(s[i])) i++;
        }

        private static object ParseValue(string s, ref int i)
        {
            SkipWs(s, ref i);
            if (i >= s.Length) return null;
            char c = s[i];
            if (c == '{') return ParseObject(s, ref i);
            if (c == '[') return ParseArray(s, ref i);
            if (c == '"') return ParseString(s, ref i);
            if (c == 't' && s.Length - i >= 4 && s.Substring(i, 4) == "true") { i += 4; return true; }
            if (c == 'f' && s.Length - i >= 5 && s.Substring(i, 5) == "false") { i += 5; return false; }
            if (c == 'n' && s.Length - i >= 4 && s.Substring(i, 4) == "null") { i += 4; return null; }
            int start = i;
            while (i < s.Length && "0123456789+-.eE".IndexOf(s[i]) >= 0) i++;
            return s.Substring(start, i - start);
        }

        private static Dictionary<string, object> ParseObject(string s, ref int i)
        {
            var dict = new Dictionary<string, object>(StringComparer.Ordinal);
            i++; // '{'
            while (true)
            {
                SkipWs(s, ref i);
                if (i >= s.Length) break;
                if (s[i] == '}') { i++; break; }
                string key = ParseString(s, ref i);
                SkipWs(s, ref i);
                if (i < s.Length && s[i] == ':') i++;
                object val = ParseValue(s, ref i);
                dict[key] = val;
                SkipWs(s, ref i);
                if (i < s.Length && s[i] == ',') { i++; continue; }
                if (i < s.Length && s[i] == '}') { i++; break; }
                break;
            }
            return dict;
        }

        private static List<object> ParseArray(string s, ref int i)
        {
            var list = new List<object>();
            i++; // '['
            while (true)
            {
                SkipWs(s, ref i);
                if (i >= s.Length) break;
                if (s[i] == ']') { i++; break; }
                list.Add(ParseValue(s, ref i));
                SkipWs(s, ref i);
                if (i < s.Length && s[i] == ',') { i++; continue; }
                if (i < s.Length && s[i] == ']') { i++; break; }
                break;
            }
            return list;
        }

        private static string ParseString(string s, ref int i)
        {
            var sb = new StringBuilder();
            if (i < s.Length && s[i] == '"') i++;
            while (i < s.Length)
            {
                char c = s[i++];
                if (c == '"') break;
                if (c == '\\' && i < s.Length)
                {
                    char e = s[i++];
                    switch (e)
                    {
                        case '"': sb.Append('"'); break;
                        case '\\': sb.Append('\\'); break;
                        case '/': sb.Append('/'); break;
                        case 'b': sb.Append('\b'); break;
                        case 'f': sb.Append('\f'); break;
                        case 'n': sb.Append('\n'); break;
                        case 'r': sb.Append('\r'); break;
                        case 't': sb.Append('\t'); break;
                        case 'u':
                            if (i + 4 <= s.Length)
                            {
                                sb.Append((char)Convert.ToInt32(s.Substring(i, 4), 16));
                                i += 4;
                            }
                            break;
                        default: sb.Append(e); break;
                    }
                }
                else
                {
                    sb.Append(c);
                }
            }
            return sb.ToString();
        }
    }

    internal sealed class ClickThroughForm : Form
    {
        public Action<int> OnHotkeyMessage;

        protected override bool ShowWithoutActivation { get { return true; } }

        protected override CreateParams CreateParams
        {
            get
            {
                CreateParams cp = base.CreateParams;
                cp.ExStyle |= Native.WS_EX_LAYERED | Native.WS_EX_TRANSPARENT | Native.WS_EX_TOOLWINDOW | Native.WS_EX_NOACTIVATE;
                return cp;
            }
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            Native.ExcludeFromCapture(this.Handle);
        }

        protected override void WndProc(ref Message m)
        {
            if (m.Msg == Native.WM_HOTKEY && OnHotkeyMessage != null)
            {
                OnHotkeyMessage(m.WParam.ToInt32());
                return;
            }
            base.WndProc(ref m);
        }
    }

    public sealed class BlinkerApp : ApplicationContext
    {
        private const string SystemPrompt =
            "You are a silent, ultra-concise quiz and question solver analyzing a screenshot.\n" +
            "Detect ALL visible quiz questions on the screen, ordered top-to-bottom, then left-to-right.\n" +
            "Return ONLY valid JSON with this exact schema:\n" +
            "{\n" +
            "  \"type\": \"single\" | \"multi\" | \"text\" | \"none\",\n" +
            "  \"answers\": [\"A\"],\n" +
            "  \"text\": \"\"\n" +
            "}\n\n" +
            "Rules:\n" +
            "1. Single question on screen:\n" +
            "   - Single-choice: \"type\": \"single\", \"answers\": [\"B\"] (exact visible label, or A, B, C, D... top-to-bottom if unlabeled), \"text\": \"\".\n" +
            "   - Multiple-choice (checkboxes): \"type\": \"multi\", \"answers\": [\"A\", \"C\"] (each correct option as its own element so they stack vertically), \"text\": \"\".\n" +
            "   - Written / fill-in-the-blank / code: \"type\": \"text\", \"answers\": [], \"text\": \"ultra-short exact answer in Slovak (1-5 words or exact value/code/formula; no full sentences, no explanation)\".\n\n" +
            "2. Multiple questions on screen (ordered top-to-bottom, then left-to-right):\n" +
            "   - If they are choice questions: set \"type\": \"multi\" and put ONE entry per question in \"answers\".\n" +
            "     - For a single-choice question, its entry is its label (e.g. \"A\").\n" +
            "     - For a multiple-choice question, concatenate its correct letters into one string (e.g. \"BCF\", or \"1,3\" if numeric).\n" +
            "     - Example for 3 questions: \"answers\": [\"A\", \"BCF\", \"B\"].\n" +
            "   - If a written question appears among choice questions, put \"\u25a1\" in \"answers\" at its position and put its ultra-short Slovak answer in \"text\".\n" +
            "   - If ALL questions on screen are written questions: set \"type\": \"text\", \"answers\": [], and list the ultra-short Slovak answers line-by-line in \"text\".\n" +
            "   - If any question on screen is unreadable, cut off, or cannot be answered reliably, SKIP it completely (omit it from \"answers\" and \"text\") and still answer all remaining answerable questions.\n\n" +
            "3. If NO quiz, test, or answerable question is visible on the screen:\n" +
            "   - Set \"type\" to \"none\", \"answers\" to [], and \"text\" to \"\".";

        private static readonly Color ChromaKey = Color.FromArgb(1, 2, 3);

        private readonly string _apiKey;
        private readonly string _model;
        private readonly string _baseUrl;
        private readonly BlinkerState _state = new BlinkerState();
        private readonly ClickThroughForm _indForm;
        private readonly ClickThroughForm _popupForm;
        private readonly Label _popupLabel;
        private readonly System.Windows.Forms.Timer _hideTimer;
        private readonly System.Windows.Forms.Timer _pulseTimer;
        private readonly System.Windows.Forms.Timer _pollTimer;
        private bool _pulseHigh = true;
        private readonly bool[] _prevDown = new bool[5];
        private readonly int[] _lastTriggerTick = new int[5];

        public BlinkerApp(string apiKey, string model, string baseUrl)
        {
            _apiKey = apiKey;
            _model = model;
            _baseUrl = baseUrl.TrimEnd('/');

            _indForm = new ClickThroughForm
            {
                FormBorderStyle = FormBorderStyle.None,
                ShowInTaskbar = false,
                TopMost = true,
                StartPosition = FormStartPosition.Manual,
                BackColor = ChromaKey,
                TransparencyKey = ChromaKey,
                Size = new Size(16, 16)
            };
            _indForm.Paint += OnIndicatorPaint;
            IntPtr _hInd = _indForm.Handle;

            _popupForm = new ClickThroughForm
            {
                FormBorderStyle = FormBorderStyle.None,
                ShowInTaskbar = false,
                TopMost = true,
                StartPosition = FormStartPosition.Manual,
                BackColor = Color.FromArgb(16, 16, 20),
                Opacity = 0.90,
                Padding = new Padding(10, 7, 10, 7),
                AutoSize = true,
                AutoSizeMode = AutoSizeMode.GrowAndShrink
            };
            _popupLabel = new Label
            {
                AutoSize = true,
                MaximumSize = new Size(340, 0),
                ForeColor = Color.FromArgb(238, 238, 244),
                BackColor = Color.Transparent,
                Font = new Font("Segoe UI", 9.5f, FontStyle.Regular)
            };
            _popupForm.Controls.Add(_popupLabel);
            IntPtr _hPop = _popupForm.Handle;

            _hideTimer = new System.Windows.Forms.Timer();
            _hideTimer.Tick += (s, e) =>
            {
                _hideTimer.Stop();
                _state.ClearIndicator();
                Render();
            };

            _pulseTimer = new System.Windows.Forms.Timer { Interval = 450 };
            _pulseTimer.Tick += (s, e) =>
            {
                _pulseHigh = !_pulseHigh;
                _indForm.Invalidate();
            };

            _indForm.OnHotkeyMessage = OnHotkey;
            IntPtr hHost = _indForm.Handle;
            Native.RegisterHotKey(hHost, 1, Native.MOD_ALT | Native.MOD_SHIFT | Native.MOD_NOREPEAT, (uint)Keys.P);
            Native.RegisterHotKey(hHost, 2, Native.MOD_ALT | Native.MOD_NOREPEAT, (uint)Keys.P);
            Native.RegisterHotKey(hHost, 3, Native.MOD_ALT | Native.MOD_CONTROL | Native.MOD_NOREPEAT, (uint)Keys.P);
            Native.RegisterHotKey(hHost, 4, Native.MOD_ALT | Native.MOD_SHIFT | Native.MOD_NOREPEAT, (uint)Keys.Q);

            // Global key-state fallback so hotkeys keep working across any focused window
            _pollTimer = new System.Windows.Forms.Timer { Interval = 35 };
            _pollTimer.Tick += OnPollHotkeys;
            _pollTimer.Start();

            // Start immediately armed with brief green flash
            _state.Armed = true;
            _state.Mode = IndicatorMode.FlashArmed;
            Render();
        }

        private static bool IsKeyDown(Keys k)
        {
            return (Native.GetAsyncKeyState((int)k) & 0x8000) != 0;
        }

        private void OnPollHotkeys(object sender, EventArgs e)
        {
            bool alt = IsKeyDown(Keys.Menu);
            bool shift = IsKeyDown(Keys.ShiftKey);
            bool ctrl = IsKeyDown(Keys.ControlKey);
            bool p = IsKeyDown(Keys.P);
            bool q = IsKeyDown(Keys.Q);

            bool[] cur = new bool[5];
            cur[1] = alt && shift && !ctrl && p;
            cur[2] = alt && !shift && !ctrl && p;
            cur[3] = alt && ctrl && !shift && p;
            cur[4] = alt && shift && !ctrl && q;

            for (int id = 1; id <= 4; id++)
            {
                bool edge = cur[id] && !_prevDown[id];
                _prevDown[id] = cur[id];
                if (edge)
                {
                    OnHotkey(id);
                }
            }
        }

        private void OnHotkey(int id)
        {
            if (id < 1 || id > 4) return;
            int now = Environment.TickCount;
            if (unchecked(now - _lastTriggerTick[id]) < 280) return;
            _lastTriggerTick[id] = now;
            if (id == 4)
            {
                ExitThread();
                return;
            }
            if (id == 1)
            {
                _state.ToggleArmed();
                Render();
                return;
            }
            if (id == 2)
            {
                int? reqId = _state.StartCapture();
                if (!reqId.HasValue) return;
                Render();
                int capturedReq = reqId.Value;
                ThreadPool.QueueUserWorkItem(_ => RunCaptureAndQuery(capturedReq));
                return;
            }
            if (id == 3)
            {
                if (_state.TogglePopup()) Render();
            }
        }

        private static string CaptureScreenBase64()
        {
            Rectangle bounds = Screen.PrimaryScreen.Bounds;
            using (var bmp = new Bitmap(bounds.Width, bounds.Height, PixelFormat.Format24bppRgb))
            using (var g = Graphics.FromImage(bmp))
            using (var ms = new MemoryStream())
            {
                g.CopyFromScreen(bounds.Location, Point.Empty, bounds.Size, CopyPixelOperation.SourceCopy);
                ImageCodecInfo jpegCodec = null;
                foreach (var codec in ImageCodecInfo.GetImageEncoders())
                {
                    if (codec.FormatID == ImageFormat.Jpeg.Guid) { jpegCodec = codec; break; }
                }
                if (jpegCodec != null)
                {
                    using (var encParams = new EncoderParameters(1))
                    {
                        encParams.Param[0] = new EncoderParameter(System.Drawing.Imaging.Encoder.Quality, 85L);
                        bmp.Save(ms, jpegCodec, encParams);
                    }
                }
                else
                {
                    bmp.Save(ms, ImageFormat.Jpeg);
                }
                return Convert.ToBase64String(ms.ToArray());
            }
        }

        private QuizAnswer QueryDeepSeek(string imageB64)
        {
            string url = _baseUrl + "/chat/completions";
            string payload =
                "{" +
                "\"model\":\"" + MiniJson.Escape(_model) + "\"," +
                "\"temperature\":0.1," +
                "\"max_tokens\":512," +
                "\"response_format\":{\"type\":\"json_object\"}," +
                "\"messages\":[" +
                  "{\"role\":\"system\",\"content\":\"" + MiniJson.Escape(SystemPrompt) + "\"}," +
                  "{\"role\":\"user\",\"content\":[" +
                    "{\"type\":\"text\",\"text\":\"Solve the quiz or question shown in this screenshot.\"}," +
                    "{\"type\":\"image_url\",\"image_url\":{\"url\":\"data:image/jpeg;base64," + imageB64 + "\"}}" +
                  "]}" +
                "]" +
                "}";

            var req = (HttpWebRequest)WebRequest.Create(url);
            req.Method = "POST";
            req.Timeout = 30000;
            req.ReadWriteTimeout = 30000;
            req.KeepAlive = false;
            req.ServicePoint.Expect100Continue = false;
            req.ContentType = "application/json";
            req.Headers["Authorization"] = "Bearer " + _apiKey;

            byte[] bodyBytes = Encoding.UTF8.GetBytes(payload);
            req.ContentLength = bodyBytes.Length;
            using (var reqStream = req.GetRequestStream())
            {
                reqStream.Write(bodyBytes, 0, bodyBytes.Length);
            }

            string rawResp;
            using (var resp = (HttpWebResponse)req.GetResponse())
            using (var reader = new StreamReader(resp.GetResponseStream(), Encoding.UTF8))
            {
                rawResp = reader.ReadToEnd();
            }

            var root = MiniJson.Parse(rawResp) as Dictionary<string, object>;
            var choices = root != null && root.ContainsKey("choices") ? root["choices"] as List<object> : null;
            var first = choices != null && choices.Count > 0 ? choices[0] as Dictionary<string, object> : null;
            var msg = first != null && first.ContainsKey("message") ? first["message"] as Dictionary<string, object> : null;
            string content = msg != null && msg.ContainsKey("content") ? Convert.ToString(msg["content"]) : "";
            return ParseAnswer(content);
        }

        private static QuizAnswer ParseAnswer(string raw)
        {
            string cleaned = (raw ?? "").Trim();
            if (cleaned.StartsWith("```"))
            {
                string[] lines = cleaned.Split(new[] { "\r\n", "\n" }, StringSplitOptions.None);
                int start = lines.Length >= 2 ? 1 : 0;
                int end = lines.Length;
                if (end > start && lines[end - 1].Trim() == "```") end--;
                cleaned = string.Join("\n", lines, start, end - start).Trim();
            }

            var data = MiniJson.Parse(cleaned) as Dictionary<string, object>;
            if (data == null) throw new Exception("Invalid JSON");

            string kind = data.ContainsKey("type") ? Convert.ToString(data["type"]).Trim().ToLowerInvariant() : "";
            var answers = new List<string>();
            if (data.ContainsKey("answers") && data["answers"] != null)
            {
                var arr = data["answers"] as List<object>;
                if (arr != null)
                {
                    foreach (var item in arr)
                    {
                        string v = Convert.ToString(item).Trim();
                        if (!string.IsNullOrEmpty(v)) answers.Add(v);
                    }
                }
                else
                {
                    string v = Convert.ToString(data["answers"]).Trim();
                    if (!string.IsNullOrEmpty(v)) answers.Add(v);
                }
            }
            string text = data.ContainsKey("text") && data["text"] != null ? Convert.ToString(data["text"]).Trim() : "";

            if (kind == "none") throw new Exception("No question");
            if (kind != "single" && kind != "multi" && kind != "text")
            {
                if (!string.IsNullOrEmpty(text) && answers.Count == 0) kind = "text";
                else if (answers.Count > 1) kind = "multi";
                else if (answers.Count == 1) kind = "single";
                else throw new Exception("Empty");
            }
            if (kind == "single" && answers.Count > 1) answers = new List<string> { answers[0] };
            if ((kind == "single" || kind == "multi") && answers.Count == 0)
            {
                if (!string.IsNullOrEmpty(text)) kind = "text";
                else throw new Exception("Missing labels");
            }
            if (kind == "text" && string.IsNullOrEmpty(text))
            {
                if (answers.Count > 0) { text = string.Join(", ", answers); answers.Clear(); }
                else throw new Exception("Missing text");
            }
            return new QuizAnswer { Kind = kind, Answers = answers, Text = text };
        }

        private void RunCaptureAndQuery(int reqId)
        {
            try
            {
                string b64 = CaptureScreenBase64();
                QuizAnswer ans = QueryDeepSeek(b64);
                _indForm.BeginInvoke((Action)(() =>
                {
                    if (_state.ApplyAnswer(reqId, ans)) Render();
                }));
            }
            catch (Exception ex)
            {
                string detail = ex.Message;
                var wex = ex as WebException;
                if (wex != null && wex.Response != null)
                {
                    try
                    {
                        using (var errResp = (HttpWebResponse)wex.Response)
                        using (var sr = new StreamReader(errResp.GetResponseStream(), Encoding.UTF8))
                        {
                            string body = sr.ReadToEnd();
                            if (body.Length > 240) body = body.Substring(0, 240);
                            detail = "HTTP " + (int)errResp.StatusCode + ": " + body;
                        }
                    }
                    catch { }
                }
                Console.WriteLine("  [!] Error: " + detail);
                try
                {
                    _indForm.BeginInvoke((Action)(() =>
                    {
                        if (_state.ApplyError(reqId)) Render();
                    }));
                }
                catch { }
            }
        }

        private void OnIndicatorPaint(object sender, PaintEventArgs e)
        {
            Graphics g = e.Graphics;
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.Clear(ChromaKey);

            switch (_state.Mode)
            {
                case IndicatorMode.FlashArmed:
                    using (var br = new SolidBrush(Color.FromArgb(34, 197, 94)))
                        g.FillEllipse(br, 2, 2, 10, 10);
                    break;
                case IndicatorMode.FlashDisarmed:
                    using (var br = new SolidBrush(Color.FromArgb(239, 68, 68)))
                        g.FillEllipse(br, 2, 2, 10, 10);
                    break;
                case IndicatorMode.Error:
                    using (var br = new SolidBrush(Color.FromArgb(249, 115, 22)))
                        g.FillEllipse(br, 2, 2, 10, 10);
                    break;
                case IndicatorMode.Loading:
                    Color c = _pulseHigh ? Color.FromArgb(240, 240, 245) : Color.FromArgb(110, 110, 120);
                    using (var br = new SolidBrush(c))
                        g.FillEllipse(br, 2, 2, 10, 10);
                    break;
                case IndicatorMode.AnswerText:
                    using (var br = new SolidBrush(Color.FromArgb(230, 230, 235)))
                        g.FillRectangle(br, 2, 2, 10, 10);
                    break;
                case IndicatorMode.AnswerLabels:
                    using (var font = new Font("Consolas", 10f, FontStyle.Bold))
                    using (var shadow = new SolidBrush(Color.FromArgb(20, 20, 24)))
                    using (var fg = new SolidBrush(Color.FromArgb(232, 232, 238)))
                    {
                        int y = 0;
                        foreach (string line in _state.Answers)
                        {
                            SizeF sz = g.MeasureString(line, font);
                            float x = Math.Max(0, _indForm.Width - sz.Width);
                            g.DrawString(line, font, shadow, x + 1, y + 1);
                            g.DrawString(line, font, fg, x, y);
                            y += (int)Math.Ceiling(sz.Height);
                        }
                    }
                    break;
            }
        }

        private void PositionBottomRight(Form form, int marginRight, int marginBottom)
        {
            Rectangle area = Screen.PrimaryScreen.Bounds;
            int x = Math.Max(0, area.Right - form.Width - marginRight);
            int y = Math.Max(0, area.Bottom - form.Height - marginBottom);
            form.Location = new Point(x, y);
        }

        private void Render()
        {
            _hideTimer.Stop();
            _pulseTimer.Stop();

            if (_state.Mode == IndicatorMode.Hidden)
            {
                _indForm.Hide();
            }
            else
            {
                if (_state.Mode == IndicatorMode.AnswerLabels)
                {
                    int maxW = 18;
                    int totalH = 0;
                    using (var g = _indForm.CreateGraphics())
                    using (var font = new Font("Consolas", 10f, FontStyle.Bold))
                    {
                        foreach (string line in _state.Answers)
                        {
                            SizeF sz = g.MeasureString(line, font);
                            maxW = Math.Max(maxW, (int)Math.Ceiling(sz.Width) + 4);
                            totalH += (int)Math.Ceiling(sz.Height);
                        }
                    }
                    _indForm.Size = new Size(maxW, Math.Max(18, totalH + 2));
                }
                else
                {
                    _indForm.Size = new Size(14, 14);
                }

                PositionBottomRight(_indForm, 10, 10);
                _indForm.Show();
                Native.ExcludeFromCapture(_indForm.Handle);
                Native.BringToTopMost(_indForm.Handle);
                _indForm.Invalidate();

                if (_state.Mode == IndicatorMode.FlashArmed || _state.Mode == IndicatorMode.FlashDisarmed)
                {
                    _hideTimer.Interval = 1500;
                    _hideTimer.Start();
                }
                else if (_state.Mode == IndicatorMode.Error)
                {
                    _hideTimer.Interval = 2000;
                    _hideTimer.Start();
                }
                else if (_state.Mode == IndicatorMode.Loading)
                {
                    _pulseHigh = true;
                    _pulseTimer.Start();
                }
                else if (_state.Mode == IndicatorMode.AnswerLabels || (_state.Mode == IndicatorMode.AnswerText && !_state.PopupOpen))
                {
                    _hideTimer.Interval = 10000;
                    _hideTimer.Start();
                }
            }

            if (_state.PopupOpen && !string.IsNullOrEmpty(_state.TextAnswer))
            {
                _popupLabel.Text = _state.TextAnswer;
                _popupForm.PerformLayout();
                PositionBottomRight(_popupForm, 10, 32);
                _popupForm.Show();
                Native.ExcludeFromCapture(_popupForm.Handle);
                Native.BringToTopMost(_popupForm.Handle);
            }
            else
            {
                _popupForm.Hide();
            }
        }

        private bool _disposed = false;

        private void CleanupResources()
        {
            if (_disposed) return;
            _disposed = true;
            try { _hideTimer.Stop(); _hideTimer.Dispose(); } catch { }
            try { _pulseTimer.Stop(); _pulseTimer.Dispose(); } catch { }
            try { _pollTimer.Stop(); _pollTimer.Dispose(); } catch { }
            try
            {
                if (_indForm != null && !_indForm.IsDisposed && _indForm.IsHandleCreated)
                {
                    Native.UnregisterHotKey(_indForm.Handle, 1);
                    Native.UnregisterHotKey(_indForm.Handle, 2);
                    Native.UnregisterHotKey(_indForm.Handle, 3);
                    Native.UnregisterHotKey(_indForm.Handle, 4);
                }
            }
            catch { }
            try { _indForm.Dispose(); } catch { }
            try { _popupForm.Dispose(); } catch { }
        }

        protected override void ExitThreadCore()
        {
            CleanupResources();
            base.ExitThreadCore();
        }

        protected override void Dispose(bool disposing)
        {
            if (disposing) CleanupResources();
            base.Dispose(disposing);
        }

        public static void Run(string apiKey, string model, string baseUrl)
        {
            ServicePointManager.DefaultConnectionLimit = 10;
            ServicePointManager.Expect100Continue = false;
            Native.DisableConsoleQuickEdit();

            Exception threadEx = null;
            var staThread = new Thread(() =>
            {
                try
                {
                    Native.SetProcessDPIAware();
                    Application.EnableVisualStyles();
                    using (var ctx = new BlinkerApp(apiKey, model, baseUrl))
                    {
                        Application.Run(ctx);
                    }
                }
                catch (Exception ex)
                {
                    threadEx = ex;
                }
            });
            staThread.SetApartmentState(ApartmentState.STA);
            staThread.IsBackground = false;
            staThread.Start();
            staThread.Join();
            if (threadEx != null) throw threadEx;
        }
    }
}
'@

if (-not ("BlinkerAI_v6.BlinkerApp" -as [type])) {
    Add-Type -AssemblyName System.Windows.Forms
    Add-Type -AssemblyName System.Drawing

    if ($PSVersionTable.PSEdition -eq "Core") {
        $seedTypes = @(
            [System.Windows.Forms.Form],
            [System.Windows.Forms.ApplicationContext],
            [System.Windows.Forms.NativeWindow],
            [System.Drawing.Bitmap],
            [System.Drawing.Graphics],
            [System.Drawing.Color],
            [System.Net.HttpWebRequest],
            [System.ComponentModel.Component],
            [System.Runtime.InteropServices.DllImportAttribute],
            [System.Threading.ThreadPool]
        )
        $refs = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
        foreach ($t in $seedTypes) {
            $asm = $t.Assembly
            if ($asm -and -not $asm.IsDynamic -and $asm.Location) {
                [void]$refs.Add($asm.Location)
                foreach ($refName in $asm.GetReferencedAssemblies()) {
                    try {
                        $loaded = [System.Reflection.Assembly]::Load($refName)
                        if ($loaded -and -not $loaded.IsDynamic -and $loaded.Location) {
                            [void]$refs.Add($loaded.Location)
                        }
                    } catch { }
                }
            }
        }
        Add-Type -TypeDefinition $csharpCode -ReferencedAssemblies ([string[]]$refs)
    } else {
        Add-Type -TypeDefinition $csharpCode -ReferencedAssemblies @(
            "System.Windows.Forms",
            "System.Drawing",
            "System"
        )
    }
}

Write-Host "blinkerAI (Windows ephemeral RAM mode) active:"
Write-Host "  Alt + Shift + P  -> Arm / Disarm"
Write-Host "  Alt + P          -> Silent capture & solve"
Write-Host "  Alt + Ctrl + P   -> Toggle answer popup / recall"
Write-Host "  Alt + Shift + Q  -> Quit & wipe trace"
Write-Host "  (or close terminal / press Ctrl+C)"

try {
    [BlinkerAI_v6.BlinkerApp]::Run($apiKey, $model, $baseUrl)
} finally {
    $apiKey = $null
    [GC]::Collect()
}
