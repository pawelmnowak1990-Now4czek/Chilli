// "Chilli" in the iOS Share sheet: selected text, a link, a photo or a screenshot goes to the
// owner's Chilli server in one tap. No fields and no questions (zero friction): a small card says
// "Saving…", then "Saved", and closes itself. Only an error waits for a tap.
//
// The server and token come from the Chilli app (ChilliSettings, shared through the App Group).

import UIKit
import UniformTypeIdentifiers

final class ShareViewController: UIViewController {

    private let card = UIView()
    private let icon = UIImageView()
    private let label = UILabel()
    private let spinner = UIActivityIndicatorView(style: .medium)
    private let doneButton = UIButton(type: .system)

    override func viewDidLoad() {
        super.viewDidLoad()
        buildCard()
        Task { await shareAndClose() }
    }

    // --- the save ---------------------------------------------------------------------------

    private func shareAndClose() async {
        guard ChilliSettings.isConfigured else {
            return showError(ChilliResult.notConfigured.message)
        }
        let shared = await SharedContent.load(from: extensionContext?.inputItems as? [NSExtensionItem] ?? [])
        let client = ChilliClient()
        let result: ChilliResult
        switch shared {
        case .image(let jpeg, let url): result = await client.saveImage(jpeg, url: url)
        case .text(let text, let url): result = await client.saveText(text, url: url)
        case .link(let url): result = await client.saveLink(url)
        case .nothing: return showError("Chilli can save text, links, photos and screenshots, but found none of them here")
        }
        if result == .saved {
            showSaved()
            try? await Task.sleep(for: .milliseconds(900))
            extensionContext?.completeRequest(returningItems: nil)
        } else {
            showError(result.message)
        }
    }

    // --- the card -----------------------------------------------------------------------------

    private func buildCard() {
        view.backgroundColor = UIColor.black.withAlphaComponent(0.25)

        card.backgroundColor = .secondarySystemBackground
        card.layer.cornerRadius = 18
        card.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(card)

        icon.image = UIImage(named: "LargeIcon")
        icon.contentMode = .scaleAspectFit
        label.text = "Saving to Chilli…"
        label.font = .preferredFont(forTextStyle: .headline)
        label.textAlignment = .center
        label.numberOfLines = 0
        spinner.startAnimating()
        doneButton.setTitle("OK", for: .normal)
        doneButton.titleLabel?.font = .preferredFont(forTextStyle: .headline)
        doneButton.isHidden = true
        doneButton.addAction(UIAction { [weak self] _ in
            self?.extensionContext?.completeRequest(returningItems: nil)
        }, for: .touchUpInside)

        let stack = UIStackView(arrangedSubviews: [icon, label, spinner, doneButton])
        stack.axis = .vertical
        stack.alignment = .center
        stack.spacing = 12
        stack.translatesAutoresizingMaskIntoConstraints = false
        card.addSubview(stack)

        NSLayoutConstraint.activate([
            card.centerXAnchor.constraint(equalTo: view.centerXAnchor),
            card.centerYAnchor.constraint(equalTo: view.centerYAnchor),
            card.widthAnchor.constraint(equalToConstant: 280),
            icon.heightAnchor.constraint(equalToConstant: 48),
            icon.widthAnchor.constraint(equalToConstant: 48),
            stack.topAnchor.constraint(equalTo: card.topAnchor, constant: 24),
            stack.bottomAnchor.constraint(equalTo: card.bottomAnchor, constant: -20),
            stack.leadingAnchor.constraint(equalTo: card.leadingAnchor, constant: 20),
            stack.trailingAnchor.constraint(equalTo: card.trailingAnchor, constant: -20),
        ])
    }

    private func showSaved() {
        spinner.stopAnimating()
        spinner.isHidden = true
        label.text = "Saved to Chilli ✓"
    }

    private func showError(_ message: String) {
        spinner.stopAnimating()
        spinner.isHidden = true
        label.text = message
        label.font = .preferredFont(forTextStyle: .body)
        doneButton.isHidden = false
    }
}
