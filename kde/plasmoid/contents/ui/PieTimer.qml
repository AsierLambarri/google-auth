import QtQuick

Canvas {
    id: pie
    property real fraction: 1.0
    property bool expiring: false

    implicitWidth: 24
    implicitHeight: 24
    width: 24
    height: 24

    onFractionChanged: requestPaint()
    onExpiringChanged: requestPaint()

    onPaint: {
        var ctx = getContext("2d");
        ctx.reset();
        var cx = width / 2;
        var cy = height / 2;
        var radius = Math.min(cx, cy) - 2;
        if (radius <= 0) return;

        // Subtle outer track ring
        ctx.beginPath();
        ctx.lineWidth = 1.5;
        ctx.strokeStyle = expiring ? "rgba(242, 139, 130, 0.28)" : "rgba(138, 180, 248, 0.24)";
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
            ctx.fillStyle = expiring ? "#f28b82" : "#8ab4f8";
            ctx.moveTo(cx, cy);
            ctx.arc(cx, cy, radius - 1, startAngle, endAngle);
            ctx.closePath();
            ctx.fill();
        }
    }
}
