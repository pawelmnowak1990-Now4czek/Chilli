// Turns what another app put into the Share sheet into one Chilli save.
//
// An app hands over a list of "attachments" (NSItemProvider), each able to give the content in
// one or more types: image, URL, plain text. Order of preference:
//   1. an image (photo, screenshot)       -> uploaded, with the page address if there is one
//   2. text that is more than an address  -> saved as a selection, with the page address
//   3. an address                         -> saved as a link (the server fetches the page)

import UIKit
import UniformTypeIdentifiers

enum SharedContent {
    case image(Data, URL?)
    case text(String, URL?)
    case link(URL)
    case nothing

    /// Longer side of an uploaded image. Share extensions get little memory, and the server
    /// shrinks images anyway (image_max_side), so a full 48 MP photo is never sent.
    static let maxImageSide: CGFloat = 2560

    static func load(from items: [NSExtensionItem]) async -> SharedContent {
        let providers = items.flatMap { $0.attachments ?? [] }
        var url: URL?
        var text: String?
        var image: Data?

        for provider in providers {
            if image == nil, provider.hasItemConformingToTypeIdentifier(UTType.image.identifier) {
                image = await loadImage(provider)
            }
            if url == nil, provider.hasItemConformingToTypeIdentifier(UTType.url.identifier) {
                let item = try? await provider.loadItem(forTypeIdentifier: UTType.url.identifier)
                if let found = item as? URL, !found.isFileURL { url = found }
            }
            if text == nil, provider.hasItemConformingToTypeIdentifier(UTType.plainText.identifier) {
                let item = try? await provider.loadItem(forTypeIdentifier: UTType.plainText.identifier)
                text = (item as? String)?.trimmingCharacters(in: .whitespacesAndNewlines)
            }
        }

        if let image { return .image(image, url) }
        if let text, !text.isEmpty {
            // Some apps share a link as text ("Look at this https://..."): the server takes the first
            // address from it. Text that is only an address is a link, not a selection.
            if let onlyURL = URL(string: text), onlyURL.scheme?.hasPrefix("http") == true, !text.contains(" ") {
                return .link(onlyURL)
            }
            return .text(text, url)
        }
        if let url, url.scheme?.hasPrefix("http") == true { return .link(url) }
        return .nothing
    }

    /// The image as JPEG, at most maxImageSide on the longer side. Photos may come as a file URL,
    /// as raw data or as a UIImage, depending on the app that shares them.
    private static func loadImage(_ provider: NSItemProvider) async -> Data? {
        guard let item = try? await provider.loadItem(forTypeIdentifier: UTType.image.identifier) else { return nil }
        let original: UIImage?
        if let image = item as? UIImage {
            original = image
        } else if let fileURL = item as? URL {
            original = UIImage(contentsOfFile: fileURL.path)
        } else if let data = item as? Data {
            original = UIImage(data: data)
        } else {
            original = nil
        }
        guard let original else { return nil }
        return resized(original).jpegData(compressionQuality: 0.85)
    }

    private static func resized(_ image: UIImage) -> UIImage {
        let side = max(image.size.width, image.size.height)
        guard side > maxImageSide else { return image }
        let scale = maxImageSide / side
        let size = CGSize(width: image.size.width * scale, height: image.size.height * scale)
        let format = UIGraphicsImageRendererFormat.default()
        format.scale = 1
        return UIGraphicsImageRenderer(size: size, format: format).image { _ in
            image.draw(in: CGRect(origin: .zero, size: size))
        }
    }
}
