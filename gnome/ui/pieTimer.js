import GObject from 'gi://GObject';
import St from 'gi://St';
import Clutter from 'gi://Clutter';
import Cairo from 'cairo';

const TWO_PI = Math.PI * 2;
const START_ANGLE = -Math.PI / 2;

export const PieTimer = GObject.registerClass(
class PieTimer extends St.DrawingArea {
    _init(size = 24) {
        super._init({
            style_class: 'gauth-pie-timer',
            width: size,
            height: size,
            y_align: Clutter.ActorAlign.CENTER,
        });

        this._fraction = 1.0;
        this._expiring = false;
        this.connect('repaint', this._onRepaint.bind(this));
    }

    update(fractionRemaining, isExpiring) {
        const clamped = Math.max(0, Math.min(1, fractionRemaining));
        if (Math.abs(clamped - this._fraction) < 0.002 && isExpiring === this._expiring)
            return;
        this._fraction = clamped;
        this._expiring = Boolean(isExpiring);
        this.queue_repaint();
    }

    _onRepaint(area) {
        const cr = area.get_context();
        try {
            const [w, h] = area.get_surface_size();
            const cx = w / 2;
            const cy = h / 2;
            const radius = Math.min(cx, cy) - 2;
            if (radius <= 0)
                return;

            // Background ring track
            if (this._expiring)
                cr.setSourceRGBA(0.949, 0.545, 0.510, 0.25); // #f28b82 muted
            else
                cr.setSourceRGBA(0.541, 0.706, 0.973, 0.22); // #8ab4f8 muted
            cr.setLineWidth(1.5);
            cr.arc(cx, cy, radius, 0, TWO_PI);
            cr.stroke();

            // Shrinking filled pie wedge (clockwise sweep matching Google Authenticator)
            if (this._fraction > 0.001) {
                if (this._expiring)
                    cr.setSourceRGBA(0.949, 0.545, 0.510, 0.95); // #f28b82
                else
                    cr.setSourceRGBA(0.541, 0.706, 0.973, 0.95); // #8ab4f8

                const sweep = TWO_PI * this._fraction;
                const startAngle = START_ANGLE + (TWO_PI - sweep);
                const endAngle = START_ANGLE + TWO_PI;

                cr.moveTo(cx, cy);
                cr.arc(cx, cy, radius - 1, startAngle, endAngle);
                cr.closePath();
                cr.fill();
            }
        } finally {
            cr.$dispose();
        }
    }
});
