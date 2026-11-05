import AppKit

// 通过管道交换非秘密表单数据；输入关闭时立即退出，不访问网络或文件。
func emit(_ value: [String: Any]) {
    guard let data = try? JSONSerialization.data(withJSONObject: value),
          let line = String(data: data, encoding: .utf8) else { return }
    print(line)
    fflush(stdout)
}

final class DesignForm: NSObject, NSApplicationDelegate, NSWindowDelegate, NSComboBoxDelegate {
    let config: [String: Any]
    var window: NSWindow!
    let cookie = NSSecureTextField()
    let cookieLabel = NSTextField(labelWithString: "")
    let androidProject = NSComboBox()
    let project = NSTextField()
    let output = NSTextField()
    let url = NSTextField()
    let requirements = NSTextField()
    let group = NSTextField()
    let board = NSTextField()
    let webp = NSButton(checkboxWithTitle: "将切图转换为 WebP", target: nil, action: nil)
    let quality = NSSlider(value: 100, minValue: 0, maxValue: 100, target: nil, action: nil)
    let qualityTitle = NSTextField(labelWithString: "WebP 质量")
    let qualityPercent = NSTextField(labelWithString: "100%")
    let error = NSTextField(wrappingLabelWithString: "")
    let submit = NSButton(title: "确认开始", target: nil, action: nil)
    let cancel = NSButton(title: "取消", target: nil, action: nil)
    var pending = false
    var finished = false
    var selectedValues: [String: Any] = [:]
    var projects: [[String: Any]] { config["projects"] as? [[String: Any]] ?? [] }
    init(_ config: [String: Any]) { self.config = config }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let appMenu = NSMenu()
        let edit = NSMenuItem(title: "编辑", action: nil, keyEquivalent: "")
        let editMenu = NSMenu(title: "编辑")
        for (title, action, key) in [("撤销", "undo:", "z"), ("剪切", "cut:", "x"),
                                     ("复制", "copy:", "c"), ("粘贴", "paste:", "v"),
                                     ("全选", "selectAll:", "a")] {
            editMenu.addItem(withTitle: title, action: Selector(action), keyEquivalent: key)
        }
        edit.submenu = editMenu
        appMenu.addItem(edit)
        NSApp.mainMenu = appMenu
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 840, height: 830),
                          styleMask: [.titled, .closable, .miniaturizable], backing: .buffered, defer: false)
        window.title = "Design to Android · 蓝湖配置"
        window.delegate = self
        window.isReleasedWhenClosed = false
        let view = window.contentView!
        let heading = NSTextField(labelWithString: "从蓝湖设计稿开始")
        heading.font = .systemFont(ofSize: 23, weight: .semibold)
        heading.frame = NSRect(x: 28, y: 784, width: 784, height: 32)
        view.addSubview(heading)
        let preview = config["preview"] as? Bool == true
        let subtitle = NSTextField(wrappingLabelWithString: preview
            ? "演示验证：提交仅验证窗口返回，不保存任务，也不会读取蓝湖或 Android 源码。"
            : "确认后自动继续。统一取图：Android 375 × 812 dp · PNG · xxhdpi · 不压缩；WebP 按下方选择。")
        subtitle.textColor = .secondaryLabelColor
        subtitle.frame = NSRect(x: 28, y: 746, width: 784, height: 30)
        view.addSubview(subtitle)
        func row(_ title: String, _ control: NSView, _ y: CGFloat) {
            let label = NSTextField(labelWithString: title)
            label.frame = NSRect(x: 28, y: y + 36, width: 784, height: 21)
            view.addSubview(label)
            control.frame = NSRect(x: 28, y: y, width: 784, height: 30)
            if let field = control as? NSTextField {
                field.usesSingleLineMode = true
                field.cell?.isScrollable = true
            }
            view.addSubview(control)
        }
        let defaults = config["defaults"] as? [String: Any] ?? [:]
        selectedValues = defaults
        let needsCookie = config["cookie_required"] as? Bool ?? true
        cookieLabel.stringValue = needsCookie ? "蓝湖 Cookie(必填)" : "更新蓝湖 Cookie(选填，留空使用已保存凭据)"
        cookieLabel.frame = NSRect(x: 28, y: 721, width: 610, height: 21)
        view.addSubview(cookieLabel)
        let cookieHelp = NSButton(title: "如何获取 Cookie", target: self, action: #selector(showCookieHelp))
        cookieHelp.bezelStyle = .rounded
        cookieHelp.frame = NSRect(x: 650, y: 715, width: 162, height: 30)
        view.addSubview(cookieHelp)
        cookie.frame = NSRect(x: 28, y: 685, width: 784, height: 30)
        cookie.usesSingleLineMode = true
        cookie.cell?.isScrollable = true
        cookie.placeholderString = needsCookie ? "请填写蓝湖请求 Cookie；内容隐藏" : "仅需更新时填写；内容隐藏，不回填"
        cookie.toolTip = "填写后点击确认开始，将保存本机蓝湖凭据。不会进入聊天、配置记录或日志。"
        view.addSubview(cookie)
        androidProject.isEditable = true
        androidProject.completes = false
        androidProject.delegate = self
        androidProject.placeholderString = "选择已配置项目或输入项目名称"
        androidProject.addItems(withObjectValues: projects.map {
            let values = $0["values"] as? [String: Any] ?? [:]
            return values["project_name"] as? String ?? $0["id"] as? String ?? ""
        })
        androidProject.stringValue = defaults["project_name"] as? String ?? ""
        row("Android 项目(必填)", androidProject, 625)
        row("根目录(必填)", project, 568)
        row("图片输出目录(必填)", output, 511)
        project.placeholderString = "/Users/yourname/Android/your-project"
        output.placeholderString = "/app/src/main/res/drawable-xxhdpi"
        project.stringValue = defaults["project_root"] as? String ?? ""
        output.stringValue = defaults["image_output_subpath"] as? String ?? ""
        url.stringValue = defaults["design_url"] as? String ?? ""
        requirements.stringValue = defaults["requirements_url"] as? String ?? ""
        group.stringValue = defaults["group_name"] as? String ?? ""
        board.stringValue = defaults["board_name"] as? String ?? ""
        url.placeholderString = "请粘贴蓝湖项目或设计图的 HTTPS 链接"
        url.toolTip = url.placeholderString
        requirements.placeholderString = "请输入本版本需求文档的 HTTPS 地址"
        requirements.toolTip = "必填；成功确认后按项目记住，当前任务独立保存。"
        group.placeholderString = "河马v2.4.8"
        board.placeholderString = "支付提醒弹窗"
        row("当前项目设计图链接(必填)", url, 454)
        row("需求文档地址(必填)", requirements, 397)
        row("分组名称(必填)", group, 340)
        row("页面图片名称(选填，为空则范围是整个分组)", board, 283)
        webp.state = (defaults["convert_to_webp"] as? Bool ?? true) ? .on : .off
        webp.frame = NSRect(x: 28, y: 235, width: 310, height: 26)
        webp.target = self
        webp.action = #selector(toggleQuality)
        view.addSubview(webp)
        qualityTitle.frame = NSRect(x: 28, y: 202, width: 500, height: 21)
        view.addSubview(qualityTitle)
        quality.frame = NSRect(x: 28, y: 166, width: 700, height: 30)
        quality.doubleValue = Double(defaults["webp_quality"] as? Int ?? 100)
        quality.isContinuous = true
        quality.target = self
        quality.action = #selector(qualityChanged)
        quality.setAccessibilityLabel("WebP 质量")
        view.addSubview(quality)
        qualityPercent.frame = NSRect(x: 744, y: 170, width: 68, height: 22)
        qualityPercent.alignment = .right
        view.addSubview(qualityPercent)
        qualityChanged()
        toggleQuality()
        error.textColor = .systemRed
        error.frame = NSRect(x: 28, y: 67, width: 784, height: 90)
        view.addSubview(error)
        cancel.frame = NSRect(x: 576, y: 24, width: 100, height: 34)
        cancel.bezelStyle = .rounded
        cancel.target = self
        cancel.action = #selector(cancelled)
        cancel.keyEquivalent = "\u{1b}"
        view.addSubview(cancel)
        submit.frame = NSRect(x: 686, y: 24, width: 125, height: 34)
        submit.bezelStyle = .rounded
        submit.target = self
        submit.action = #selector(submitted)
        submit.keyEquivalent = "\r"
        view.addSubview(submit)
        window.center()
        window.makeKeyAndOrderFront(nil)
        window.makeFirstResponder(androidProject)
        NSApp.activate(ignoringOtherApps: true)
        emit(["action": "ready"])
        DispatchQueue.global().async { [weak self] in
            while let line = readLine() {
                guard let data = line.data(using: .utf8),
                      let response = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { continue }
                DispatchQueue.main.async { self?.received(response) }
            }
            DispatchQueue.main.async { self?.finish() }
        }
    }
    @objc func submitted() {
        guard !pending else { return }
        guard let accountID = selectedValues["account_id"] as? String, !accountID.isEmpty else {
            error.stringValue = "无法确定本机蓝湖凭据，请检查本机账号设置。"
            return
        }
        pending = true
        submit.isEnabled = false
        cancel.isEnabled = false
        error.stringValue = "正在本地校验…"
        emit(["action": "submit", "content": [
            "account_id": accountID,
            "project_name": androidProject.stringValue,
            "cookie_input": cookie.stringValue,
            "01_android_project_root": project.stringValue,
            "02_image_output_path": output.stringValue,
            "03_convert_to_webp": webp.state == .on,
            "04_webp_quality": quality.integerValue,
            "05_design_url": url.stringValue,
            "08_requirements_url": requirements.stringValue,
            "06_group_name": group.stringValue,
            "07_board_name": board.stringValue
        ]])
    }
    func comboBoxSelectionDidChange(_ notification: Notification) {
        let index = androidProject.indexOfSelectedItem
        guard projects.indices.contains(index), let values = projects[index]["values"] as? [String: Any] else { return }
        selectedValues = values
        androidProject.stringValue = values["project_name"] as? String ?? ""
        project.stringValue = values["project_root"] as? String ?? ""
        output.stringValue = values["image_output_subpath"] as? String ?? ""
        url.stringValue = values["design_url"] as? String ?? ""
        requirements.stringValue = values["requirements_url"] as? String ?? ""
        group.stringValue = values["group_name"] as? String ?? ""
        board.stringValue = values["board_name"] as? String ?? ""
        webp.state = (values["convert_to_webp"] as? Bool ?? true) ? .on : .off
        quality.doubleValue = Double(values["webp_quality"] as? Int ?? 100)
        qualityChanged()
        toggleQuality()
        cookie.stringValue = ""
        let needsCookie = projects[index]["cookie_required"] as? Bool ?? true
        cookieLabel.stringValue = needsCookie ? "蓝湖 Cookie(必填)" : "更新蓝湖 Cookie(选填，留空使用已保存凭据)"
        cookie.placeholderString = needsCookie ? "请填写蓝湖请求 Cookie；内容隐藏" : "仅需更新时填写；内容隐藏，不回填"
        error.stringValue = ""
    }
    @objc func qualityChanged() {
        quality.doubleValue = quality.doubleValue.rounded()
        qualityPercent.stringValue = "\(quality.integerValue)%"
    }
    @objc func toggleQuality() {
        let hidden = webp.state != .on
        qualityTitle.isHidden = hidden
        quality.isHidden = hidden
        qualityPercent.isHidden = hidden
    }
    @objc func showCookieHelp() {
        let alert = NSAlert()
        alert.messageText = "如何获取蓝湖 Cookie"
        alert.informativeText = "1. 在你已登录蓝湖的浏览器中打开目标设计项目。\n2. 打开开发者工具（Chrome/macOS：⌥⌘I），切到 Network（网络），刷新页面。\n3. 选择一个发往 lanhuapp.com 的已登录请求，在 Headers（标头）→ Request Headers（请求标头）找到 Cookie。\n4. 复制 Cookie 的完整值，粘贴到本窗口。应包含 session 和 user_token；不要复制响应的 Set-Cookie。\n\n只粘贴到本机配置窗口，不要发到聊天或截图中。"
        alert.addButton(withTitle: "知道了")
        alert.beginSheetModal(for: window)
    }
    func received(_ response: [String: Any]) {
        if response["status"] as? String == "accepted" { finish(); return }
        pending = false
        submit.isEnabled = true
        cancel.isEnabled = true
        let errors = response["errors"] as? [String] ?? ["本地校验失败，请检查配置后重试。"]
        error.stringValue = errors.joined(separator: "\n")
    }
    @objc func cancelled() {
        guard !pending else { return }
        emit(["action": "cancel"])
        finish()
    }
    func windowShouldClose(_ sender: NSWindow) -> Bool {
        if pending { return false }
        cancelled()
        return false
    }
    func finish() {
        guard !finished else { return }
        finished = true
        NSApp.terminate(nil)
    }
}

guard let line = readLine(), let data = line.data(using: .utf8),
      let config = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { exit(2) }
let app = NSApplication.shared
app.setActivationPolicy(.regular)
let delegate = DesignForm(config)
app.delegate = delegate
app.run()
