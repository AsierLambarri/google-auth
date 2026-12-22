import QtQuick
import org.kde.kirigami as Kirigami

Canvas {
    id: pie
    property real fraction: 1.0
    property bool expiring: false
    property color normalColor: Kirigami.Theme.highlightColor
    property color warningColor: Kirigami.Theme.negativeTextColor

    implicitWidth: 24
    implicitHeight: 24
    width: 24
    height: 24

    onFractionChanged: requestPaint()
    onExpiringChanged: requestPaint()
    onNormalColorChanged: requestPaint()
    onWarningColorChanged: requestPaint()

    onPaint: {
        var ctx = getContext("2d");
        ctx.reset();
        var cx = width / 2;
        var cy = height / 2;
        var radius = Math.min(cx, cy) - 2;
        if (radius <= 0) return;

        var c = expiring ? warningColor : normalColor;

        // Subtle outer track ring adapting to active Breeze / Kirigami theme
        ctx.beginPath();
        ctx.lineWidth = 1.5;
        ctx.strokeStyle = Qt.rgba(c.r, c.g, c.b, 0.26);
        ctx.arc(cx, cy, radius, 0, Math.PI * 2);
        ctx.stroke();

        // Shrinking clockwise pie wedge (matching Google Authenticator)
        var frac = Math.max(0, Math.min(1, fraction));
        if (frac > 0.002) {
            var startBase = -Math.PI / 2;
            var twoPi = Math.PI * 2;
            var sweep = twoPi * frac;
            var startAngle = startBase + (twoPi - sweep);
            var endAngle = startBase + twoPi;

            ctx.beginPath();
            ctx.fillStyle = Qt.rgba(c.r, c.g, c.b, 0.95);
            ctx.moveTo(cx, cy);
            ctx.arc(cx, cy, radius - 1, startAngle, endAngle);
            ctx.closePath();
            ctx.fill();
        }
    }
}
