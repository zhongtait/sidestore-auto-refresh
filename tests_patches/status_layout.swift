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
    }
}
