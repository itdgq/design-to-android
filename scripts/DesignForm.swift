import AppKit

// 通过管道交换非秘密表单数据；输入关闭时立即退出，不访问网络或文件。
func emit(_ value: [String: Any]) {
    guard let data = try? JSONSerialization.data(withJSONObject: value),
          let line = String(data: data, encoding: .utf8) else { return }
    print(line)
    fflush(stdout)
}

final class FlippedProjectList: NSView {
    override var isFlipped: Bool { true }
}

final class RequirementsPathField: NSTextField {
    var chooseFile: (() -> Void)?

    override func mouseDown(with event: NSEvent) {
        chooseFile?()
    }
}

final class DesignForm: NSObject, NSApplicationDelegate, NSWindowDelegate {
    let config: [String: Any]
    var window: NSWindow!
    let cookie = NSSecureTextField()
    let cookieLabel = NSTextField(labelWithString: "")
    let androidProject = NSTextField()
    let projectSelector = NSView()
    let projectPicker = NSButton(title: "▾", target: nil, action: nil)
    var projectPopover: NSPopover?
    let project = NSTextField()
    let output = NSTextField()
    let url = NSTextField()
    let requirements = RequirementsPathField()
    let requirementsSelector = NSBox()
    let requirementsPicker = NSButton(title: "▾", target: nil, action: nil)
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
    var projects: [[String: Any]]
    init(_ config: [String: Any]) {
        self.config = config
        self.projects = config["projects"] as? [[String: Any]] ?? []
    }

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
        androidProject.placeholderString = "选择已配置项目或输入项目名称"
        androidProject.usesSingleLineMode = true
        androidProject.cell?.isScrollable = true
        androidProject.stringValue = defaults["project_name"] as? String ?? ""
        androidProject.frame = NSRect(x: 0, y: 0, width: 752, height: 30)
        projectSelector.addSubview(androidProject)
        projectPicker.frame = NSRect(x: 752, y: 0, width: 32, height: 30)
        projectPicker.bezelStyle = .rounded
        projectPicker.toolTip = "查看已保存项目，点击每条右侧的 × 可删除配置"
        projectPicker.target = self
        projectPicker.action = #selector(showProjects)
        projectSelector.addSubview(projectPicker)
        row("Android 项目(必填)", projectSelector, 625)
        row("根目录(必填)", project, 568)
        row("图片输出目录(必填)", output, 511)
        project.placeholderString = "/Users/yourname/Android/your-project"
        output.placeholderString = "/app/src/main/res/drawable-xxhdpi"
        project.stringValue = defaults["project_root"] as? String ?? ""
        output.stringValue = defaults["image_output_subpath"] as? String ?? ""
        url.stringValue = defaults["design_url"] as? String ?? ""
        requirements.stringValue = defaults["requirements_path"] as? String ?? ""
        group.stringValue = defaults["group_name"] as? String ?? ""
        board.stringValue = defaults["board_name"] as? String ?? ""
        url.placeholderString = "请粘贴蓝湖项目或设计图的 HTTPS 链接"
        url.toolTip = url.placeholderString
        requirements.placeholderString = "请选择本地需求文档路径（PDF / Word / MD / TXT）"
        requirements.toolTip = "点击选择本地文件；成功确认后按项目记住，当前任务独立保存。"
        requirements.isEditable = false
        requirements.isSelectable = true
        requirements.usesSingleLineMode = true
        requirements.cell?.isScrollable = true
        requirements.isBezeled = false
        requirements.isBordered = false
        requirements.drawsBackground = false
        requirements.chooseFile = { [weak self] in self?.chooseRequirementsFile() }
        requirementsSelector.boxType = .custom
        requirementsSelector.titlePosition = .noTitle
        requirementsSelector.borderType = .lineBorder
        requirementsSelector.borderWidth = 1
        requirementsSelector.borderColor = .separatorColor
        requirementsSelector.fillColor = .textBackgroundColor
        requirementsSelector.cornerRadius = 3
        requirementsSelector.contentViewMargins = .zero
        requirementsPicker.isBordered = false
        requirementsPicker.toolTip = "选择本地需求文档"
        requirementsPicker.setAccessibilityLabel("选择本地需求文档")
        requirementsPicker.target = self
        requirementsPicker.action = #selector(chooseRequirementsFile)
        group.placeholderString = "河马v2.4.8"
        board.placeholderString = "支付提醒弹窗"
        row("当前项目设计图链接(必填)", url, 454)
        row("需求文档路径(必填)", requirementsSelector, 397)
        if let content = requirementsSelector.contentView {
            let bounds = content.bounds
            requirements.frame = NSRect(x: 4, y: 0, width: bounds.width - 36, height: bounds.height)
            requirementsPicker.frame = NSRect(x: bounds.width - 32, y: 0, width: 32, height: bounds.height)
            content.addSubview(requirements)
            content.addSubview(requirementsPicker)
        }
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
        error.stringValue = config["root_notice"] as? String ?? ""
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
    @objc func chooseRequirementsFile() {
        guard !pending, window.attachedSheet == nil else { return }
        projectPopover?.close()
        projectPopover = nil
        let panel = NSOpenPanel()
        panel.title = "选择需求文档"
        panel.prompt = "选择"
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.allowedFileTypes = ["pdf", "doc", "docx", "md", "markdown", "txt"]
        if !requirements.stringValue.isEmpty {
            let directory = URL(fileURLWithPath: requirements.stringValue).deletingLastPathComponent()
            var isDirectory: ObjCBool = false
            if FileManager.default.fileExists(atPath: directory.path, isDirectory: &isDirectory),
               isDirectory.boolValue {
                panel.directoryURL = directory
            }
        }
        panel.beginSheetModal(for: window) { [weak self] result in
            guard result == .OK, let url = panel.url else { return }
            self?.requirements.stringValue = url.path
            self?.error.stringValue = ""
        }
    }

    var selectedProjectID: String? {
        guard let root = selectedValues["project_root"] as? String, root == project.stringValue else { return nil }
        return selectedValues["project_id"] as? String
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
        var content: [String: Any] = [
            "account_id": accountID,
            "project_name": androidProject.stringValue,
            "cookie_input": cookie.stringValue,
            "01_android_project_root": project.stringValue,
            "02_image_output_path": output.stringValue,
            "03_convert_to_webp": webp.state == .on,
            "04_webp_quality": quality.integerValue,
            "05_design_url": url.stringValue,
            "08_requirements_path": requirements.stringValue,
            "06_group_name": group.stringValue,
            "07_board_name": board.stringValue
        ]
        if let identifier = selectedProjectID {
            content["selected_project_id"] = identifier
        }
        emit(["action": "submit", "content": content])
    }
    @objc func showProjects() {
        guard !pending else { return }
        if projectPopover?.isShown == true {
            projectPopover?.close()
            projectPopover = nil
            return
        }
        if projects.isEmpty {
            error.stringValue = "尚未保存 Android 项目，可以直接输入项目名称和根目录。"
            return
        }
        let rowHeight: CGFloat = 38
        let width: CGFloat = 784
        let document = FlippedProjectList(frame: NSRect(x: 0, y: 0, width: width,
                                                       height: rowHeight * CGFloat(projects.count)))
        for (index, entry) in projects.enumerated() {
            let values = entry["values"] as? [String: Any] ?? [:]
            let name = values["project_name"] as? String ?? entry["id"] as? String ?? ""
            let root = entry["root"] as? String ?? ""
            let item = NSView(frame: NSRect(x: 0, y: CGFloat(index) * rowHeight,
                                            width: width, height: rowHeight))
            let choice = NSButton(title: name + "  —  " + root, target: self,
                                  action: #selector(projectChosen(_:)))
            choice.tag = index
            choice.isBordered = false
            choice.alignment = .left
            choice.font = .systemFont(ofSize: 13)
            choice.toolTip = root
            choice.frame = NSRect(x: 12, y: 3, width: width - 64, height: 32)
            item.addSubview(choice)
            let remove = NSButton(title: "×", target: self, action: #selector(projectRemoveRequested(_:)))
            remove.tag = index
            remove.bezelStyle = .rounded
            remove.isEnabled = config["preview"] as? Bool != true
            remove.toolTip = "删除「" + name + "」的本机项目登记和已保存配置"
            remove.frame = NSRect(x: width - 44, y: 5, width: 32, height: 28)
            item.addSubview(remove)
            document.addSubview(item)
        }
        let visibleHeight = min(CGFloat(projects.count) * rowHeight, rowHeight * 7)
        let scroll = NSScrollView(frame: NSRect(x: 0, y: 0, width: width, height: visibleHeight))
        scroll.borderType = .noBorder
        scroll.hasVerticalScroller = projects.count > 7
        scroll.documentView = document
        let content = NSViewController()
        content.view = scroll
        let popup = NSPopover()
        popup.behavior = .transient
        popup.contentViewController = content
        popup.contentSize = NSSize(width: width, height: visibleHeight)
        projectPopover = popup
        popup.show(relativeTo: projectSelector.bounds, of: projectSelector, preferredEdge: .minY)
    }

    @objc func projectChosen(_ sender: NSButton) {
        let index = sender.tag
        guard projects.indices.contains(index), let values = projects[index]["values"] as? [String: Any] else { return }
        projectPopover?.close()
        projectPopover = nil
        selectedValues = values
        androidProject.stringValue = values["project_name"] as? String ?? ""
        project.stringValue = values["project_root"] as? String ?? ""
        output.stringValue = values["image_output_subpath"] as? String ?? ""
        url.stringValue = values["design_url"] as? String ?? ""
        requirements.stringValue = values["requirements_path"] as? String ?? ""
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

    @objc func projectRemoveRequested(_ sender: NSButton) {
        guard !pending, projects.indices.contains(sender.tag) else { return }
        let item = projects[sender.tag]
        guard let identifier = item["id"] as? String,
              let root = item["root"] as? String else { return }
        let values = item["values"] as? [String: Any] ?? [:]
        let name = values["project_name"] as? String ?? identifier
        projectPopover?.close()
        projectPopover = nil
        let alert = NSAlert()
        alert.messageText = "删除已保存项目「" + name + "」？"
        alert.informativeText = "只会删除本工具的项目登记、保存的表单配置及对应目录授权，不会删除 Android 工程、图片或其他项目的配置。"
        alert.addButton(withTitle: "删除配置")
        alert.addButton(withTitle: "取消")
        alert.beginSheetModal(for: window) { [weak self] response in
            guard response == .alertFirstButtonReturn, let self = self, !self.pending else { return }
            self.pending = true
            self.submit.isEnabled = false
            self.cancel.isEnabled = false
            self.projectPicker.isEnabled = false
            self.error.stringValue = "正在删除本机项目配置…"
            emit(["action": "remove_project", "project_id": identifier, "project_root": root])
        }
    }

    func completeProjectRemoval(_ response: [String: Any]) {
        pending = false
        submit.isEnabled = true
        cancel.isEnabled = true
        projectPicker.isEnabled = true
        guard let identifier = response["project_id"] as? String,
              let index = projects.firstIndex(where: { $0["id"] as? String == identifier }) else { return }
        let removed = projects.remove(at: index)
        let oldRoot = removed["root"] as? String ?? ""
        let selectedID = selectedProjectID
        let chosen = selectedID == identifier ||
                     (selectedID == nil && !oldRoot.isEmpty && project.stringValue == oldRoot)
        if chosen {
            selectedValues.removeValue(forKey: "project_id")
            androidProject.stringValue = ""
            project.stringValue = ""
            output.stringValue = ""
            url.stringValue = ""
            requirements.stringValue = ""
            group.stringValue = ""
            board.stringValue = ""
        }
        error.stringValue = response["warning"] as? String ?? "项目配置已删除；Android 工程与图片均保留。"
        if !projects.isEmpty { showProjects() }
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
        let status = response["status"] as? String ?? ""
        if status == "accepted" { finish(); return }
        if status == "project_removed" {
            completeProjectRemoval(response)
            return
        }
        pending = false
        submit.isEnabled = true
        cancel.isEnabled = true
        projectPicker.isEnabled = true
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
