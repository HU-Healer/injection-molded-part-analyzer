using System;
using System.Diagnostics;
using System.Drawing;
using System.Windows.Forms;
using System.IO;
using System.Linq;
using System.Globalization;

sealed class RoundButton : Button {
    bool hover, pressed;
    public RoundButton() { DoubleBuffered = true; }
    protected override void OnMouseEnter(EventArgs e) { base.OnMouseEnter(e); hover=true; Invalidate(); }
    protected override void OnMouseLeave(EventArgs e) { base.OnMouseLeave(e); hover=pressed=false; Invalidate(); }
    protected override void OnMouseDown(MouseEventArgs e) { base.OnMouseDown(e); pressed=true; Invalidate(); }
    protected override void OnMouseUp(MouseEventArgs e) { base.OnMouseUp(e); pressed=false; Invalidate(); }
    protected override void OnPaint(PaintEventArgs e) {
        var g=e.Graphics;
        g.Clear(Parent.BackColor);
        g.SmoothingMode=System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
        bool primary=ForeColor==Color.White;
        var fill=primary ? (pressed ? Color.FromArgb(0,68,132) : hover ? Color.FromArgb(0,85,165) : BackColor)
                         : (hover ? Color.FromArgb(226,238,252) : Parent.BackColor);
        using (var path=new System.Drawing.Drawing2D.GraphicsPath()) {
            int d=16, x=Width-d-2, y=Height-d-2;
            path.AddArc(1,1,d,d,180,90); path.AddArc(x,1,d,d,270,90);
            path.AddArc(x,y,d,d,0,90); path.AddArc(1,y,d,d,90,90); path.CloseFigure();
            using(var brush=new SolidBrush(fill)) g.FillPath(brush,path);
            if ((Focused && ShowFocusCues) || (!primary && FlatAppearance.BorderSize>0))
                using(var pen=new Pen(Focused && ShowFocusCues ? Color.DeepSkyBlue : Color.FromArgb(191,209,229))) g.DrawPath(pen,path);
        }
        TextRenderer.DrawText(g,Text,Font,ClientRectangle,Enabled ? ForeColor : Color.SlateGray,
            TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter);
    }
}

// The file picker is interactive before Python, Qt or OCCT is loaded.
sealed class FileWindow : Form {
    readonly System.Collections.Generic.List<IDisposable> resources = new System.Collections.Generic.List<IDisposable>();
    T Own<T>(T value) where T : IDisposable {
        resources.Add(value);
        return value;
    }
    protected override void Dispose(bool disposing) {
        base.Dispose(disposing);
        if (disposing) {
            foreach (var item in resources) item.Dispose();
            resources.Clear();
        }
    }
    static readonly string Core = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "workbench", "注塑零件分析工具.exe");
    readonly Label hint = new Label();
    readonly Button open = new RoundButton();
    readonly Panel card = new Panel();
    bool opening;
    static Process Launch(string args) {
        return Process.Start(new ProcessStartInfo(Core, args) { UseShellExecute = false });
    }
    static string Quote(string value) {
        var text = new System.Text.StringBuilder("\"");
        int slashes = 0;
        foreach (char c in value) {
            if (c == '\\') { slashes++; continue; }
            text.Append('\\', c == '"' ? 2 * slashes + 1 : slashes);
            text.Append(c);
            slashes = 0;
        }
        return text.Append('\\', 2 * slashes).Append('"').ToString();
    }
    [STAThread] static int Main(string[] args) {
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        if (!File.Exists(Core)) { MessageBox.Show("请保留完整软件目录，包括 workbench 文件夹。"); return 1; }
        bool verify = args.Length == 4 && args[0] == "--verify-review" && args[2] == "--verify-output";
        if (args.Length > 0 && !verify) {
            using (var child = Launch(String.Join(" ", args.Select(Quote)))) {
                child.WaitForExit(); return child.ExitCode;
            }
        }
        using (var home = new FileWindow()) {
            if (verify) home.Shown += delegate { home.BeginInvoke(new Action(delegate {
                home.Refresh();
                if (!home.open.Visible || !home.open.Enabled || !home.IsHandleCreated) throw new InvalidOperationException();
                Directory.CreateDirectory(args[3]);
                File.WriteAllText(Path.Combine(args[3], "launcher-ready.txt"),
                    ((DateTime.UtcNow.Ticks - 621355968000000000L) / 1e7).ToString("R", CultureInfo.InvariantCulture));
                using (var bitmap = new Bitmap(home.Width, home.Height)) {
                    home.DrawToBitmap(bitmap, home.BoundsWithOrigin());
                    bitmap.Save(Path.Combine(args[3], "launcher.png"), System.Drawing.Imaging.ImageFormat.Png);
                }
                home.OpenModel(args[1], args[3]);
            })); };
            Application.Run(home);
            return Environment.ExitCode;
        }
    }
    Rectangle BoundsWithOrigin() { return new Rectangle(Point.Empty, Size); }
    FileWindow() {
        Text = "注塑零件分析工具 0.3.13 预览版";
        Icon = Own(Icon.ExtractAssociatedIcon(Application.ExecutablePath));
        Font = Own(new Font("Microsoft YaHei UI", 10));
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = Color.FromArgb(244,247,250);
        ForeColor = Color.FromArgb(24,52,77);
        var area = Screen.FromPoint(Cursor.Position).WorkingArea;
        Size = new Size(Math.Min(1480,area.Width-16),Math.Min(940,area.Height-48)); MinimumSize = new Size(600,400);
        card.BackColor = BackColor; card.SetBounds((ClientSize.Width-540)/2,(ClientSize.Height-240)/2,540,240);
        card.Anchor = AnchorStyles.None; Controls.Add(card);
        var symbol = new PictureBox { Image = Own(Icon.ToBitmap()), SizeMode = PictureBoxSizeMode.Zoom };
        symbol.SetBounds(250,12,40,40); card.Controls.Add(symbol);
        var title = new Label { Text = "拖入 STEP，开始看图", Font = Own(new Font(Font.FontFamily,22,FontStyle.Bold,GraphicsUnit.Pixel)), TextAlign = ContentAlignment.MiddleCenter };
        title.SetBounds(0,62,540,36); card.Controls.Add(title);
        hint.Text = "查看尺寸    ·    检查筋位和柱位    ·    核对拔模方向";
        hint.ForeColor = Color.SlateGray; hint.TextAlign = ContentAlignment.MiddleCenter;
        hint.SetBounds(5,101,530,26); card.Controls.Add(hint);
        AddButton(open, "打开 STEP", 161,145,true,delegate { Pick("STEP 模型|*.step;*.stp"); });
        AddButton(new RoundButton(), "打开项目", 281,145,false,delegate { Pick("分析项目|*.ima-project"); });
        var demo = new RoundButton();
        AddButton(demo,"查看示例壳体",198,196,false,delegate { OpenModel(null,null); });
        demo.FlatAppearance.BorderSize = 0; AcceptButton = open;
        AllowDrop = true;
        DragEnter += (s,e) => { if (Dropped(e)!=null) e.Effect = DragDropEffects.Copy; };
        DragDrop += (s,e) => { var path = Dropped(e); if (path!=null) OpenModel(path,null); };
    }
    static string Dropped(DragEventArgs e) {
        var paths = e.Data.GetData(DataFormats.FileDrop) as string[];
        return paths != null && paths.Length == 1 && File.Exists(paths[0]) &&
            new[]{".step",".stp",".ima-project"}.Contains(Path.GetExtension(paths[0]).ToLowerInvariant()) ? paths[0] : null;
    }
    protected override bool ProcessCmdKey(ref Message msg, Keys key) {
        if (key == (Keys.Control | Keys.O)) { open.PerformClick(); return true; }
        return base.ProcessCmdKey(ref msg,key);
    }
    void AddButton(Button b,string text,int x,int y,bool primary,EventHandler handler) {
        var blue = Color.FromArgb(0,103,192);
        b.Text=text; b.SetBounds(x,y,y>190 ? 144 : primary ? 108 : 98,44); b.Font=Own(new Font(Font.FontFamily,13,FontStyle.Bold,GraphicsUnit.Pixel)); b.FlatStyle=FlatStyle.Flat;
        b.ForeColor=primary ? Color.White : blue; b.BackColor=primary ? blue : Color.White;
        b.FlatAppearance.BorderColor=primary ? blue : Color.LightSteelBlue;
        b.Cursor=Cursors.Hand; b.Click+=handler; card.Controls.Add(b);
    }
    void Pick(string filter) {
        using (var picker = new OpenFileDialog { Filter=filter })
            if (picker.ShowDialog(this)==DialogResult.OK) OpenModel(picker.FileName,null);
    }
    void OpenModel(string path,string verify) {
        if (opening) return;
        opening=true; card.Enabled=false; UseWaitCursor=true;
        hint.Text="正在打开三维工作台…"; Refresh();
        try {
            var args = verify != null
                ? "--verify-review " + Quote(Path.GetFullPath(path)) + " --verify-output " + Quote(verify)
                : path == null ? "--demo" : Quote(Path.GetFullPath(path));
            var child=Launch(args);
            var timer=new Timer { Interval=60 };
            timer.Tick += delegate {
                child.Refresh();
                if (!child.HasExited && child.MainWindowHandle==IntPtr.Zero) return;
                timer.Stop(); timer.Dispose();
                if (verify!=null) { Hide(); child.WaitForExit(); }
                if (child.HasExited) {
                    Environment.ExitCode=child.ExitCode;
                    if (verify==null && child.ExitCode!=0)
                        MessageBox.Show(this, "三维工作台启动失败，退出码 " + child.ExitCode, "打开失败");
                }
                child.Dispose(); Close();
            };
            timer.Start();
        } catch (Exception ex) {
            opening=false; card.Enabled=true; UseWaitCursor=false; hint.Text=ex.Message;
        }
    }
}
