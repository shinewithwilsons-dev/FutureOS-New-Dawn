#version 140
// SPDX-FileCopyrightText: © 2026 Toparma Ltd
in vec2 texcoord0;
out vec4 fragColor;
// Future Liquid: one faint ring runs outward from the middle and bends the picture like a lens,
// and one streak of light crosses it. At progress 1 the picture is untouched.
uniform sampler2D sampler;
uniform vec4 modulation;
uniform float saturation;
uniform float progress;

void main()
{
    vec2 p = texcoord0 - vec2(0.5);
    float d = length(p);
    float left = 1.0 - progress;
    float ring = exp(-pow((d - progress * 0.85) * 7.0, 2.0)) * left;
    vec2 uv = texcoord0 - p / max(d, 0.001) * ring * 0.012;
    vec4 c = texture(sampler, clamp(uv, 0.0, 1.0));
    float across = texcoord0.x * 0.8 + texcoord0.y * 0.35;
    float streak = exp(-pow((across - progress * 1.5 + 0.15) * 6.0, 2.0)) * left;
    c.rgb += vec3((ring * 0.05 + streak * 0.12) * c.a);
    c.rgb = min(c.rgb, vec3(c.a));
    float grey = dot(c.rgb, vec3(0.2126, 0.7152, 0.0722));
    c.rgb = mix(vec3(grey), c.rgb, saturation);
    fragColor = c * modulation;
}
