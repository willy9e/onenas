import UIKit

/// Leaves what's typed in this app as it's typed. It's looked for on the NAS, or becomes a name or a
/// tag there, and to the NAS a curly quote is another letter than a straight one: "Dad's papers" would
/// be a second folder beside the first, and words in quotes not be searched for as a phrase. iOS makes
/// the one of the other as one types, and a long dash of two short ones.
///
/// SwiftUI has nothing that stops it, and `autocorrectionDisabled` doesn't. UIKit has it for one field
/// at a time (`UITextField.appearance()` takes it, and then crashes at the first search field), so each
/// is told as it begins to be typed in, those in alerts and search bars too.
@MainActor
final class ExactWords: NSObject {
    static let shared = ExactWords()

    func begin() {
        let center = NotificationCenter.default
        center.addObserver(self, selector: #selector(line), name: UITextField.textDidBeginEditingNotification, object: nil)
        center.addObserver(self, selector: #selector(lines), name: UITextView.textDidBeginEditingNotification, object: nil)
    }

    @objc private func line(_ note: Notification) {
        guard let field = note.object as? UITextField, field.smartQuotesType != .no || field.smartDashesType != .no else { return }
        field.smartQuotesType = .no
        field.smartDashesType = .no
        field.reloadInputViews()        // the keyboard has asked by now
    }

    @objc private func lines(_ note: Notification) {
        guard let field = note.object as? UITextView, field.smartQuotesType != .no || field.smartDashesType != .no else { return }
        field.smartQuotesType = .no
        field.smartDashesType = .no
        field.reloadInputViews()
    }
}
