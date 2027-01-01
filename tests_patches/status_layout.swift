// The proposed width is what remains after list margins and the disclosure indicator.
@main struct StatusLayout {
    @MainActor static func main() {
        func measure(_ title: String, _ value: String, width: CGFloat = 246,
                     size: DynamicTypeSize = .large, direction: LayoutDirection = .leftToRight) -> Int {
            let row = LCValueRow(Text(verbatim: title).font(.system(size: 17))) {
                Text(verbatim: value).font(.system(size: 15))
            }
            .environment(\.dynamicTypeSize, size)
            .environment(\.layoutDirection, direction)
            let renderer = ImageRenderer(content: row)
            renderer.proposedSize = ProposedViewSize(width: width, height: nil)
            guard let image = renderer.cgImage else { fatalError("No status row rendered") }
            precondition(image.width == Int(width), "Row overflowed the available space")
            return image.height
        }

        let normal = measure("签名状态", "已选择团队")
        precondition(normal == 44)
        precondition(measure("配对状态", "配对文件可用") == normal)
        precondition(measure("证书到期时间", "2027/12/26 17:55", width: 272) == normal)
        precondition(measure("Apple ID", "long.account.name.for.layout.testing@example.org", width: 200) > normal)
        precondition(measure("配对状态", "配对文件可用", size: .accessibility5) > normal)
        precondition(measure("Pairing Status", "Unknown (last known: Pairing file available)", width: 205) > normal)
        precondition(measure("מצב", "זמין", direction: .rightToLeft) == normal)

        // Form insets belong outside the content label. Verify the compact
        // settings label still produces a full 44-point row with those insets.
        let compact = LCListRow(title: Text("Connection"), icon: "network", minimumHeight: 28)
            .padding(.vertical, 8).frame(minHeight: 44)
        let compactRenderer = ImageRenderer(content: compact)
        compactRenderer.proposedSize = ProposedViewSize(width: 280, height: nil)
        precondition(compactRenderer.cgImage?.height == 44)

        for width in [320, 375, 600, 744, 768, 1024, 1194, 1366] {
            let content = Color(red: 1, green: 0, blue: 0)
                .modifier(LCReadableContent()).frame(width: CGFloat(width), height: 80)
            let renderer = ImageRenderer(content: content)
            guard let image = renderer.cgImage else { fatalError("No readable content rendered") }
            let bitmap = NSBitmapImageRep(cgImage: image)
            let redColumns = (0..<image.width).filter { x in
                guard let pixel = bitmap.colorAt(x: x, y: 40) else { return false }
                return pixel.redComponent > 0.9 && pixel.greenComponent < 0.1
            }
            precondition(redColumns.count == min(width, 760), "Content width did not adapt to the window")
            precondition(redColumns.first == (width - min(width, 760)) / 2, "Content is not centered")
        }
    }
}
