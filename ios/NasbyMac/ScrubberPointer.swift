import SwiftUI

extension View {
    /// The place in a film under the pointer, over its line: nil once the pointer leaves. A finger has no
    /// such thing, so only the Mac has this.
    func pointedPlace(_ place: Binding<Double?>, length: Double) -> some View {
        modifier(PointedPlace(place: place, length: length))
    }
}

private struct PointedPlace: ViewModifier {
    @Binding var place: Double?
    var length: Double
    @State private var width: CGFloat = 0

    func body(content: Content) -> some View {
        content
            .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
            .onContinuousHover { phase in
                switch phase {
                case .active(let point): place = Double(min(1, max(0, point.x / max(1, width)))) * length
                case .ended: place = nil
                }
            }
            // The bar going from under the pointer ends nothing by itself
            .onDisappear { place = nil }
    }
}
