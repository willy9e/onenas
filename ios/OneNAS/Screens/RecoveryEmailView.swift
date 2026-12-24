import SwiftUI

/// Where the code for a forgotten password goes: the web app's Settings, Security, "Password reset by
/// email", without the email account that sends, which is a page of its own here. An address counts once
/// the code that was sent to it has been typed in. Setting one and turning it off take the password.
/// For the owner.
struct RecoveryEmailView: View {
    @Environment(Session.self) private var session
    @Environment(\.dynamicTypeSize) private var type
    @State private var standing: Loaded<Standing> = .waiting
    /// The page is read again after every change, and a pull can come in between.
    @State private var round = Round()
    /// The address being typed. It starts as the one a code is waiting for, as on the web.
    @State private var email = ""
    @State private var prefilled = false
    @State private var code = ""
    /// What the password is being asked for, and what has been typed of it.
    @State private var question: Question?
    @State private var password = ""
    /// What the NAS is at: one thing at a time.
    @State private var doing: Doing?
    @State private var problem: String?
    @State private var said: Said?
    @FocusState private var typing: Field?

    private enum Field { case email, code }

    var body: some View {
        LoadedView(state: standing, retry: load, showsWayOut: false) { standing in
            switch standing {
            case .ready(let setup, let alerts):
                form(setup, alerts: alerts)
            case .notOwner, .missing:
                CardList {
                    if let note = Self.note(for: standing) {
                        Section { EmptyNote(icon: note.icon, title: note.title, text: note.text) }
                    }
                }
                .pulledDown { await load() }
            }
        }
        .navigationTitle("Recovery email address")
        .navigationBarTitleDisplayMode(.inline)
        .problem($problem)
        .said($said)
        .task { await load() }
        .alert(question?.title ?? "", isPresented: Binding(get: { question != nil }, set: { if !$0 { question = nil } }), presenting: question) { what in
            SecureField("Your OneNAS password", text: $password)
            Button(what.yes, role: what == .turnOff ? .destructive : nil) { confirmed(what) }.disabled(password.isEmpty)
            Button("Cancel", role: .cancel) { password = "" }
        } message: { what in
            Text(what.text)
        }
    }

    private func form(_ setup: ResetSetup, alerts: Bool) -> some View {
        CardForm {
            SettingsIntro(text: Self.intro(twofa: setup.twofa, alerts: alerts))
            if setup.isOn {
                Section {
                    on(setup.email)
                    Button(role: .destructive) { ask(.turnOff) } label: {
                        HStack(spacing: 8) {
                            Text("Turn off")
                            Spacer(minLength: 8)
                            if doing == .turningOff { ProgressView() }
                        }
                        .contentShape(Rectangle())
                    }
                    .disabled(doing != nil)
                    .accessibilityLabel("Turn off password reset by email")
                    .accessibilityIdentifier("recoveryOff")
                }
            }
            if !setup.canSend {
                Section {
                    SettingsWarning(text: Self.cantSend)
                    NavigationLink(value: Route.setting("reset")) {
                        SettingsLabel(title: "Sending email", icon: "paperplane",
                                      detail: "Any email account can send the codes. Gmail, iCloud and Outlook need an app password, not your normal one.")
                    }
                    .accessibilityIdentifier("recoverySetUpSending")
                }
            }
            Section {
                TextField(Self.fieldTitle(isOn: setup.isOn), text: $email, prompt: .standIn("you@example.com"))
                    .keyboardType(.emailAddress)
                    .textContentType(.emailAddress)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .foregroundStyle(Theme.ink)
                    .focused($typing, equals: .email)
                    .submitLabel(setup.canSend ? .send : .done)
                    .onSubmit { if Self.canSend(email, setup), doing == nil { ask(.send(Self.address(email), replacing: setup.pending != nil)) } }
                    .accessibilityLabel(Self.fieldTitle(isOn: setup.isOn))
                    .accessibilityIdentifier("recoveryEmail")
            } header: {
                Text(Self.fieldTitle(isOn: setup.isOn))
            } footer: {
                Text("Pick one only you can read, ideally not the same account OneNAS sends from.")
            }
            Section { send(setup) }
            if let pending = setup.pending {
                Section {
                    TextField("Code from that email", text: $code, prompt: .standIn("1234 5678"))
                        .keyboardType(.numberPad)
                        .textContentType(.oneTimeCode)
                        .font(.title3.monospacedDigit())
                        .foregroundStyle(Theme.ink)
                        .focused($typing, equals: .code)
                        .onChange(of: code) { if code.count > Self.longest { code = String(code.prefix(Self.longest)) } }
                        .accessibilityLabel("Code from that email")
                        .accessibilityIdentifier("recoveryCode")
                    Button { ask(.again(pending)) } label: {
                        HStack(spacing: 8) {
                            SettingsLabel(title: doing == .sendingAgain ? "Sending the code…" : "Send a new code", icon: "arrow.clockwise")
                            Spacer(minLength: 8)
                            if doing == .sendingAgain { ProgressView() }
                        }
                        .contentShape(Rectangle())
                    }
                    .disabled(doing != nil || !setup.canSend)
                    .opacity(setup.canSend ? 1 : 0.45)
                    .accessibilityIdentifier("recoveryAgain")
                } header: {
                    Text("Code from that email")
                } footer: {
                    Text(Self.waitingWords(for: pending, inPlaceOf: setup.email))
                }
                Section {
                    Button { confirm() } label: {
                        HStack(spacing: 8) {
                            if doing == .confirming { ProgressView().tint(Theme.shared.accentInk) }
                            Text("Confirm")
                        }
                        .frame(maxWidth: .infinity)
                        .contentShape(Rectangle())
                    }
                    .filledRow(enabled: Self.canConfirm(code) && doing == nil)
                    .accessibilityIdentifier("recoveryConfirm")
                }
            }
        }
        .scrollDismissesKeyboard(.interactively)
        .pulledDown { await load() }
        .aloud(doing?.words ?? "")
    }

    /// "On", and where the codes go. One under the other in large type.
    private func on(_ address: String) -> some View {
        let layout = type.isAccessibilitySize ? AnyLayout(VStackLayout(alignment: .leading, spacing: 6))
                                              : AnyLayout(HStackLayout(alignment: .firstTextBaseline, spacing: 8))
        return layout {
            Chip(text: "On")
            Text(Self.goesTo(address))
                .foregroundStyle(Theme.ink)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.vertical, 2)
        .accessibilityElement(children: .combine)
    }

    /// The button that sends a code. It's the filled one while it's the next thing to do: with an address
    /// on already, or a code waiting to be typed in, it stands back.
    @ViewBuilder private func send(_ setup: ResetSetup) -> some View {
        let can = Self.canSend(email, setup) && doing == nil
        let title = doing == .sending ? "Sending the code…" : "Send a confirmation code"
        let what = Question.send(Self.address(email), replacing: setup.pending != nil)
        if setup.isOn || setup.pending != nil {
            Button { ask(what) } label: {
                HStack(spacing: 8) {
                    SettingsLabel(title: title, icon: "paperplane")
                    Spacer(minLength: 8)
                    if doing == .sending { ProgressView() }
                }
                .contentShape(Rectangle())
            }
            .disabled(!can)
            .opacity(Self.canSend(email, setup) ? 1 : 0.45)
            .accessibilityIdentifier("recoverySend")
        } else {
            Button { ask(what) } label: {
                HStack(spacing: 8) {
                    if doing == .sending { ProgressView().tint(Theme.shared.accentInk) }
                    Text(title)
                }
                .frame(maxWidth: .infinity)
                .contentShape(Rectangle())
            }
            .filledRow(enabled: can)
            .accessibilityIdentifier("recoverySend")
        }
    }

    // ---------------------------------------------------------------- what the page says

    /// How it stands for whoever opened the page.
    enum Standing: Equatable {
        /// Not the owner's account: the NAS refuses it all of this.
        case notOwner
        /// A OneNAS from before passwords could be reset by email.
        case missing
        /// It can be set up, or is. `alerts`: the NAS can reach a phone as well, to say a password was reset.
        case ready(ResetSetup, alerts: Bool)
    }

    /// Asks the NAS how it stands. What it refuses, or doesn't know of yet, is a way of standing and no
    /// failure: the page says so in its own words.
    nonisolated static func standing(at client: OneNASClient) async throws -> Standing {
        do {
            // Four words of the line over the page hang on this. Without an answer they're left out
            async let alerts = try? client.sendsAlerts()
            guard let setup = try await client.resetSetup() else { return .missing }
            return .ready(setup, alerts: await alerts == true)
        } catch APIError.notAllowed {
            // Before the NAS has said whose account this is
            return .notOwner
        }
    }

    /// What stands in the form's place for whom there's none.
    nonisolated static func note(for standing: Standing) -> (icon: String, title: String, text: String)? {
        switch standing {
        case .ready: nil
        case .notOwner: ("person.crop.circle", "For the owner",
                         "Only the owner's password is reset by email, and only the owner sets that up. If you forget yours, the owner can give you a new one.")
        case .missing: ("envelope", "Not on this OneNAS yet", "This OneNAS can't reset a password by email yet. It comes with an update.")
        }
    }

    /// The web's line over the page. It ends on how a reset is told: by email, and on the phone where the
    /// NAS sends alerts.
    nonisolated static func intro(twofa: Bool, alerts: Bool) -> String {
        "If you forget your password, “Forgot password?” on the sign-in page emails a one-time code to the address below. "
            + (twofa ? "Because two-step sign-in is on, a reset also needs your authenticator app or a recovery code."
                     : "Turn on two-step sign-in too: then someone who gets into your email still can't reset it.")
            + " Every browser is signed out after a reset, and you're told by email\(alerts ? " and on your phone" : "")."
    }

    /// The web disables its button and says this when the mouse is over it. Here it stands above the way
    /// to where the email account is set.
    nonisolated static let cantSend = "Set up sending email first. OneNAS has no email account to send a code with yet."

    nonisolated static func fieldTitle(isOn: Bool) -> String { isOn ? "Use a different address" : "Recovery email address" }

    /// "Reset codes go to you@example.com.", the address standing out as on the web.
    nonisolated static func goesTo(_ address: String) -> AttributedString {
        var name = AttributedString(address)
        name.inlinePresentationIntent = .stronglyEmphasized
        return AttributedString("Reset codes go to ") + name + AttributedString(".")
    }

    /// Under the field for the code: where it went, how long it's good for, and whose place the address
    /// takes when another one is on.
    nonisolated static func waitingWords(for pending: String, inPlaceOf now: String = "") -> String {
        "A code of 8 digits went to \(pending). It works for 15 minutes. Check spam if it isn't there in a minute."
            + (now.isEmpty || now == pending ? "" : " Once it's confirmed, reset codes go there and no longer to \(now).")
    }

    nonisolated static func sent(to address: String) -> String { "Code sent to \(address). Check spam if it isn't there in a minute." }
    nonisolated static func turnedOn(to address: String) -> String { "Password reset by email is on, to \(address)" }
    nonisolated static let turnedOff = "Password reset by email is off"

    // Said after what went wrong when the NAS may have done it all the same: its answer never came
    nonisolated static let maySend = "If a code arrives all the same, pull down here and type it in."
    nonisolated static let mayBeOn = "It may be on all the same: pull down to look again."
    nonisolated static let mayBeOff = "It may be off all the same: pull down to look again."

    /// What's typed for an address, as it's sent.
    nonisolated static func address(_ typed: String) -> String { typed.trimmingCharacters(in: .whitespacesAndNewlines) }

    /// Whether a code can be asked for. Whether it's an address at all is for the NAS to say.
    nonisolated static func canSend(_ typed: String, _ setup: ResetSetup) -> Bool { setup.canSend && !address(typed).isEmpty }

    /// As much as the web's field takes: a code with room for spaces.
    nonisolated static let longest = 12

    /// The digits of what's typed for a code, as the ones the NAS sent: "1234 5678" is 12345678, and so
    /// is one typed on a keyboard with other digits.
    nonisolated static func digits(in typed: String) -> String {
        typed.compactMap(\.wholeNumberValue).filter { (0...9).contains($0) }.map(String.init).joined()
    }

    /// A code has eight digits. The NAS counts anything else as a wrong try, of which a code has five,
    /// and which add up to the wait after too many wrong passwords.
    nonisolated static func canConfirm(_ typed: String) -> Bool { digits(in: typed).count == 8 }

    /// What went wrong, for the phone: the NAS's word for no email account points at the web's page.
    nonisolated static func words(forRefusal words: String) -> String {
        words.hasPrefix("Set up sending email first") ? cantSend : words
    }

    /// What the password is asked for.
    enum Question: Equatable {
        /// A code is to go to this address. `replacing`: one went out before, which stops working then.
        case send(String, replacing: Bool)
        /// Another one, to the address the last went to.
        case again(String)
        case turnOff

        /// The web's words over its question.
        var title: String {
            switch self {
            case .send, .again: "Set the recovery email"
            case .turnOff: "Turn off password reset by email"
            }
        }

        var text: String {
            let what = switch self {
            case .send(let address, let replacing): "A confirmation code goes to \(address)." + (replacing ? " The code sent before stops working." : "")
            case .again(let address): "A new code goes to \(address). The one before stops working."
            case .turnOff: "A forgotten password can then only be reset on the NAS itself."
            }
            return "\(what)\n\nType your OneNAS password, to be sure it's you."
        }

        var yes: String { self == .turnOff ? "Turn off" : "Send the code" }
    }

    /// What the NAS is being asked to do.
    enum Doing: Equatable {
        case sending, sendingAgain, confirming, turningOff

        /// Said by VoiceOver, which doesn't see the wheel turn. An email can take a while to go out.
        var words: String {
            switch self {
            case .sending, .sendingAgain: "Sending the code"
            case .confirming: "Checking the code"
            case .turningOff: "Turning it off"
            }
        }
    }

    // ---------------------------------------------------------------- doing it

    private func load() async {
        // An account that isn't the owner's is refused all of it: there's nothing to ask for
        guard session.config?.me.owner != false else { return standing = .here(.notOwner) }
        await session.load($standing, round: $round) { try await Self.standing(at: $0) }
        if !prefilled, case .ready(let setup, _)? = standing.value {
            prefilled = true
            if email.isEmpty { email = setup.pending ?? "" }
        }
    }

    /// Asks for the password. The keyboard goes first: the question brings its own.
    private func ask(_ what: Question) {
        typing = nil
        password = ""
        question = what
    }

    private func confirmed(_ what: Question) {
        let typed = password, asked = session.client
        (question, password) = (nil, "")
        // What comes up while the question is still going away may never be seen
        let gone = ContinuousClock.now + .milliseconds(600)
        switch what {
        case .send: doing = .sending
        case .again: doing = .sendingAgain
        case .turnOff: doing = .turningOff
        }
        Task {
            var sentTo: String?, isOff = false
            let why: String?
            switch what {
            case .send(let address, _), .again(let address):
                why = await session.attempt(inDoubt: Self.maySend) {
                    sentTo = try await $0.sendRecoveryCode(to: address, password: typed)
                }
            case .turnOff:
                why = await session.attempt(inDoubt: Self.mayBeOff) {
                    try await $0.removeRecoveryEmail(password: typed)
                    isOff = true
                }
            }
            await load()
            try? await Task.sleep(until: gone)
            doing = nil
            // Signed out meanwhile, or in to another NAS: this is no news of that one
            guard session.client === asked else { return }
            problem = why.map(Self.words(forRefusal:))
            if let sentTo {
                // What was typed was for the code before, which doesn't work any more
                code = ""
                said = Said(Self.sent(to: sentTo))
                // As on the web: the code is the next thing to type, and iOS offers the one from Mail
                typing = .code
            }
            if isOff { said = Said(Self.turnedOff) }
        }
    }

    private func confirm() {
        guard Self.canConfirm(code), doing == nil else { return }
        let digits = Self.digits(in: code), asked = session.client
        typing = nil
        doing = .confirming
        Task {
            var now: String?
            let why = await session.attempt(inDoubt: Self.mayBeOn) {
                now = try await $0.confirmRecoveryEmail(code: digits)
            }
            await load()
            doing = nil
            guard session.client === asked else { return }
            problem = why
            if let now {
                (email, code) = ("", "")
                said = Said(Self.turnedOn(to: now))
            }
        }
    }
}
