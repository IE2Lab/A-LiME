"""this module is to try the pylint using a poorer code structure"""


class MyPerson:
    """This is a trial for pylint"""

    def __init__(self, name, age, gender):
        self.name = name
        self.age = age
        self.gender = gender
        self.asked_for_name = False

    def get_name(self):
        """ This returns the name of the person"""
        self.asked_for_name = True
        return self.name
    def get_age(self):
        """ this gives you the age"""
        return self.age
    def get_gender(self):
        """ this gives you back the gender"""
        return self.gender


a = MyPerson("mike", 23, "Male").get_name()
print(a)
