import SwiftUI

/// The web's card of an upload on its way (.upcard in app.css): which file, how far, how fast, and a way to stop. It
/// floats over the page, so it takes no band of the window.
struct MacUploadCard: View {
    @State private var askingToStop = false

    /// There's one to show: while the NAS is away the strip says that instead.
    static var isShown: Bool { Uploads.shared.busy && !Uploads.shared.waits }

    /// "2 of 5" where there's more than one.
    static func count(_ done: Int, of total: Int) -> String { total > 1 ? "\(min(done + 1, total).formatted()) of \(total.formatted())" : "" }

    var body: some View {
        if Self.isShown { card }
    }

    private var card: some View {
        let uploads = Uploads.shared, pace = uploads.pace, shape = RoundedRectangle(cornerRadius: 20, style: .continuous)
        return VStack(spacing: 0) {
            HStack(spacing: 8) {
                WebIcon(name: "upload", otherwise: "arrow.up").foregroundStyle(Theme.shared.accent)
                Text(uploads.sendingName).fontWeight(.semibold).lineLimit(1).truncationMode(.tail).frame(maxWidth: .infinity, alignment: .leading)
                Text(Self.count(uploads.done, of: uploads.total)).foregroundStyle(Theme.muted)
                Button { askingToStop = true } label: {
                    WebIcon(name: "x", otherwise: "xmark", size: 16).foregroundStyle(Theme.muted).frame(width: 32, height: 32).contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .disabled(pace?.isStopping == true)
                .help("Stop")
                .accessibilityLabel("Stop the upload")
                .padding(.vertical, -4).padding(.trailing, -8)
            }
            .font(.system(size: 12.5))
            .foregroundStyle(Theme.ink)
            GeometryReader { box in
                ZStack(alignment: .leading) {
                    Theme.line
                    Theme.shared.fill.frame(width: box.size.width * (pace?.share ?? 0))
                }
            }
            .frame(height: 4)
            .clipShape(RoundedRectangle(cornerRadius: 4))
            .padding(.top, 8).padding(.bottom, 6)
            .accessibilityHidden(true)
            // It looks again every second: the speed changes also when nothing goes
            TimelineView(.periodic(from: .now, by: 1)) { time in
                HStack(spacing: 12) {
                    Text(pace?.amounts ?? "")
                    Spacer(minLength: 0)
                    Text(pace?.words(at: time.date) ?? "")
                }
            }
            .font(.system(size: 11.5)).monospacedDigit().foregroundStyle(Theme.muted)
            .frame(minHeight: 17)
        }
        .padding(.horizontal, 14).padding(.top, 10).padding(.bottom, 11)
        .background(Theme.card, in: shape)
        .overlay(shape.strokeBorder(Theme.line))
        .shadow(color: .black.opacity(0.09), radius: 16, y: 12)
        .frame(width: 380)
        .padding(.bottom, 20)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("uploads")
        .confirmationDialog("Stop the upload?", isPresented: $askingToStop, titleVisibility: .visible) {
            Button("Stop the upload", role: .destructive) { uploads.stopSending() }
            Button("Keep sending", role: .cancel) {}
        } message: {
            Text("The files that have arrived stay. The rest aren't sent.")
        }
    }
}
