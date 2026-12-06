def normalize_turn(value):
    if type(value) is not int or value not in (0, 90, 180, 270):
        raise ValueError('invalid_turn')
    return value


def table_dimensions(width, height, turn):
    return (height, width) if normalize_turn(turn) in (90, 270) else (width, height)


def _inside(cell, width, height):
    x, y = cell
    if type(x) is not int or type(y) is not int or not (0 <= x < width and 0 <= y < height):
        raise ValueError('outside_coordinate_frame')
    return x, y


def paper_to_table(cell, width, height, turn):
    x, y = _inside(cell, width, height)
    match normalize_turn(turn):
        case 0:
            return x, y
        case 90:
            return height - 1 - y, x
        case 180:
            return width - 1 - x, height - 1 - y
        case 270:
            return y, width - 1 - x


def table_to_paper(cell, width, height, turn):
    x, y = _inside(cell, *table_dimensions(width, height, turn))
    match turn:
        case 0:
            return x, y
        case 90:
            return y, height - 1 - x
        case 180:
            return width - 1 - x, height - 1 - y
        case 270:
            return width - 1 - y, x
